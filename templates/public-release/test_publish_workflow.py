import contextlib
import hashlib
import io
import json
import re
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "templates/github"))

import lint_workflows  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_bundle  # noqa: E402

WORKFLOW = ROOT / ".github/workflows/publish-workflow.yml"
EXAMPLE_LOCK = ROOT / "templates/public-release/workflow.lock.example.json"
IMAGE_JOBS = {"amd64": "ubuntu-24.04", "arm64": "ubuntu-24.04-arm"}


class PublishWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")
        self.lines = [lint_workflows.strip_comment(line) for line in self.text.splitlines()]
        self.jobs = {
            name: "\n".join(self.lines[start:end])
            for name, start, end in lint_workflows.workflow_jobs(self.lines)
        }

    def test_lints_clean(self):
        self.assertEqual(lint_workflows.lint_text(self.text), [])

    def test_only_trigger_is_workflow_dispatch(self):
        self.assertEqual(lint_workflows.workflow_triggers(self.lines), {"workflow_dispatch"})

    def test_refuses_refs_other_than_main(self):
        self.assertIn('if [ "$GITHUB_REF" != "refs/heads/main" ]; then', self.jobs["build"])
        self.assertIn("exit 1", self.jobs["build"])
        needs = "    needs: [build, build-image-amd64, build-image-arm64]\n"
        self.assertIn(needs, self.jobs["publish"])
        for arch in IMAGE_JOBS:
            self.assertIn("    needs: build\n", self.jobs[f"build-image-{arch}"])
        self.assertIn("    if: github.ref == 'refs/heads/main'\n", self.jobs["publish"])

    def test_write_permissions_only_in_the_release_job(self):
        image_jobs = {f"build-image-{arch}" for arch in IMAGE_JOBS}
        self.assertEqual(set(self.jobs), {"build", "publish", *image_jobs})
        self.assertIn("    environment: release\n", self.jobs["publish"])
        for permission in ("contents: write", "id-token: write", "attestations: write"):
            self.assertIn(permission, self.jobs["publish"])
            self.assertNotIn(permission, self.jobs["build"])
        self.assertNotIn(": write", self.jobs["build"])
        self.assertIn("packages: write", self.jobs["publish"])
        for name in {"build", *image_jobs}:
            self.assertNotIn(": write", self.jobs[name], name)
        self.assertIn("permissions: {}\n", self.text)

    def test_image_jobs_build_natively_and_cannot_push(self):
        for arch, runner in IMAGE_JOBS.items():
            job = self.jobs[f"build-image-{arch}"]
            with self.subTest(arch=arch):
                self.assertIn(f"    runs-on: {runner}\n", job)
                self.assertIn("    permissions:\n      contents: read\n    steps:\n", job)
                self.assertRegex(job, r"uses: docker/setup-buildx-action@[0-9a-f]{40}\n")
                self.assertIn("driver: docker-container\n", job)
                self.assertIn(
                    f"docker buildx build --platform linux/{arch} --provenance=false"
                    f" --sbom=false \\\n            --output type=oci,dest=image-{arch}.oci.tar"
                    " devcontainer/base",
                    job,
                )
                self.assertIn("uses: actions/upload-artifact@", job)
                self.assertIn(f"name: image-{arch}\n          path: image-{arch}.oci.tar\n", job)
                for command in ("docker login", "skopeo", "cosign", "--push"):
                    self.assertNotIn(command, job)

    def test_the_release_job_checks_pushes_indexes_signs_and_records_the_image(self):
        job = self.jobs["publish"]
        for arch in IMAGE_JOBS:
            self.assertIn(f"name: image-{arch}\n          path: images\n", job)
        order = [
            "uses: actions/download-artifact@",
            "build_bundle.py check-image",
            "sha256sum --check",
            "docker login ghcr.io",
            "skopeo --version",
            "skopeo copy --preserve-digests",
            '"oci-archive:images/image-$arch.oci.tar" "docker://$image:$tag-$arch"',
            'docker buildx imagetools create --tag "$image:$tag" "$image@$amd64" "$image@$arm64"',
            'sign --yes "$image@$digest"',
            "build_bundle.py add-image",
            "gh release create",
        ]
        positions = [job.index(text) for text in order]
        self.assertEqual(positions, sorted(positions))
        self.assertIn(f"image={build_bundle.IMAGE_REPOSITORY}\n", job)

    def test_the_release_job_signs_with_the_cosign_of_the_example_lock(self):
        verifier = json.loads(EXAMPLE_LOCK.read_bytes())["verifier"]
        job = self.jobs["publish"]
        self.assertIn(f'COSIGN_VERSION: "{verifier["version"]}"\n', job)
        self.assertIn(f"COSIGN_SHA256: {verifier['platforms']['linux-amd64']['sha256']}\n", job)

    def test_every_action_is_pinned_by_commit(self):
        uses = re.findall(r"^\s*(?:- )?uses:\s*(\S+)", "\n".join(self.lines), re.M)
        self.assertGreaterEqual(len(uses), 5)
        for value in uses:
            with self.subTest(uses=value):
                self.assertIsNone(lint_workflows.uses_pin_problem(value))


class ImageStepTests(unittest.TestCase):
    """The publish job's `check-image` and `add-image` steps of build_bundle.py."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)

    def run_step(self, *argv: str) -> int:
        with contextlib.redirect_stderr(io.StringIO()):
            return build_bundle.main(list(argv))

    def archive(self, platform="linux/amd64", entries=1, media_type=None) -> Path:
        files = {}

        def blob(document) -> dict:
            data = json.dumps(document).encode()
            digest = hashlib.sha256(data).hexdigest()
            files[f"blobs/sha256/{digest}"] = data
            return {"digest": f"sha256:{digest}"}

        system, architecture = platform.split("/")
        config = blob({"os": system, "architecture": architecture})
        manifest = blob({"config": config})
        manifest["mediaType"] = media_type or build_bundle.IMAGE_MANIFEST_TYPE
        files["index.json"] = json.dumps({"manifests": [manifest] * entries}).encode()
        path = self.base / "image.oci.tar"
        with tarfile.open(path, "w") as archive:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        return path

    def check(self, path: Path) -> int:
        return self.run_step("check-image", "--archive", str(path), "--platform", "linux/amd64")

    def test_only_one_image_manifest_of_the_expected_platform_passes(self):
        self.assertEqual(self.check(self.archive()), 0)
        cases = {
            "other platform": {"platform": "linux/arm64"},
            "attestation manifest": {"entries": 2},
            "nested index": {"media_type": "application/vnd.oci.image.index.v1+json"},
            "no manifest": {"entries": 0},
        }
        for label, case in cases.items():
            with self.subTest(label):
                self.assertEqual(self.check(self.archive(**case)), 1)

    def test_the_release_manifest_records_the_image_once(self):
        path = self.base / "release-manifest.json"
        path.write_bytes(build_bundle.encode(build_bundle.release_manifest("a" * 40, b"x")))
        digest = f"sha256:{'b' * 64}"
        record = ["add-image", "--release-manifest", str(path), "--digest"]
        self.assertEqual(self.run_step(*record, "latest"), 1)
        self.assertEqual(self.run_step(*record, digest), 0)
        self.assertEqual(
            json.loads(path.read_bytes())["image"],
            {"reference": "ghcr.io/samata-ml/workflow-devcontainer", "digest": digest},
        )
        self.assertEqual(self.run_step(*record, digest), 1)


if __name__ == "__main__":
    unittest.main()
