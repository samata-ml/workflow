---
name: add-dataset
description: Onboard a new sample tabular classification dataset into the samata-ml/datasets repository as datasets/{id}/descriptor.ts and datasheet.md. Pins the upstream CSV by URL, SHA-256 and byte length (remoteSource or buildSource), profiles the exact pinned bytes, checks permissive licensing and classification-only scope, prepares a minor release, and runs the samata-ml consumer upgrade check. Use when the user invokes /add-dataset or asks to add, curate, or document a sample dataset.
argument-hint: '<csv-url-or-repo-id> [target=<col>] [positive=<val>] [id=<slug>] [domain=<domain>] [difficulty=<level>] [focus="..."]'
---

# Add Sample Classification Dataset (`/add-dataset`)

Sample datasets are authored in the `samata-ml/datasets` repository (`github.com/samata-ml/datasets`), released as annotated Git tags and consumed by samata-ml as the git dependency `github:samata-ml/datasets#v<version>`, never from npm. The repository holds **no dataset bytes**: each descriptor pins its upstream CSV, and the samata-ml build downloads, verifies, prepares and profiles it.

Onboard a single dataset by producing two artifacts in the datasets repository:

1. `datasets/{id}/descriptor.ts` — the typed authored contract, `satisfies AuthoredDatasetDescriptor`, including exactly one source pin.
2. `datasets/{id}/datasheet.md` — the human-readable Dataset Card in Markdown with Hugging Face front matter. samata-ml compiles it to `datasheet.html` during its `bun run build`.

Never commit `data.csv` or any other data file (`.csv`, `.tsv`, `.zip`, `.data` and similar): `tests/layout.test.ts` fails on any data file anywhere in the repository and on any file in `datasets/{id}/` other than these two. Keep downloaded bytes in a scratch directory outside the repository.

The source of truth for every rule below is the repository itself: `README.md` (contents, responsibility split, SemVer rules), `src/types.ts` (the contract), `src/constants.ts` (licence and URL allow-lists, transforms), `src/validate.ts` (descriptor-only validation), `src/sources.ts` (acquisition and transforms) and `datasets/iris/descriptor.ts` (a complete example). The consumer contract is samata-ml's `specification/sample-datasets.md`.

## 1. Invocation & Argument Contract

Parse `$ARGUMENTS` using the parameter specification below before fetching files or running scripts.

### Accepted Inputs

| Parameter                                 | Required    | Accepted Formats & Examples                                                                                                                                                           | Default / Fallback Behavior                                                                             |
| :---------------------------------------- | :---------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | :------------------------------------------------------------------------------------------------------ |
| **Dataset Source** (positional or `url=`) | **Yes**     | - Direct raw CSV URL: `https://raw.githubusercontent.com/.../penguins.csv`<br>- Canonical repository ID/URL: `uci:17`, `openml:40945`, `hf:scikit-learn/iris`, or dataset landing URL | If missing or ambiguous across multiple mirrors, **stop and ask** using the Missing-Input Prompt below. |
| `target=<col>`                            | Recommended | Exact target column name in the CSV (e.g., `target=diagnosis`, `target=y`)                                                                                                            | Infer from canonical dataset documentation and confirm in the final summary.                            |
| `positive=<val>`                          | Optional    | Positive class label for binary classification (e.g., `positive=M`, `positive=yes`, `positive=1`)                                                                                     | Infer minority or clinically/socially positive class; omit for multiclass targets.                      |
| `id=<slug>`                               | Optional    | Kebab-case directory name under the datasets repository's `datasets/` folder, equal to the descriptor `id` (e.g., `id=pima-diabetes` → `datasets/pima-diabetes/`)                     | Derive kebab-case slug from the canonical dataset name.                                                 |
| `domain=<domain>`                         | Optional    | One of: `biology`, `healthcare`, `finance`, `criminal-justice`, `social-science`, `marketing`                                                                                         | Infer from dataset subject matter.                                                                      |
| `difficulty=<level>`                      | Optional    | One of: `beginner`, `intermediate`, `advanced`                                                                                                                                        | Infer from dimensionality, missingness, encoding complexity, and fairness/leakage traps.                |
| `focus="<text>"`                          | Optional    | Pedagogical emphasis or known pitfall to highlight in `ethics`, `tags`, and Section 5 of `datasheet.md`                                                                               | Automatically document all traps discovered during the 6-point data quality audit.                      |

A local file is not a source: every source must be a public, commit- or version-pinned HTTPS URL that can be added to an allow-list.

### Valid Invocation Patterns

```text
# 1. Minimal invocation (direct raw CSV + target)
/add-dataset https://raw.githubusercontent.com/mwaskom/seaborn-data/master/penguins.csv target=species

# 2. Canonical repository ID with positive-class label and catalogue badges
/add-dataset uci:17 target=Diagnosis positive=M domain=healthcare difficulty=beginner

# 3. Upstream repository with an explicit id and difficulty
/add-dataset url=https://github.com/propublica/compas-analysis id=compas-recidivism target=two_year_recid positive=1 domain=criminal-justice difficulty=advanced

# 4. Full specification with pedagogical focus
/add-dataset id=bank-marketing url=https://archive.ics.uci.edu/dataset/222/bank+marketing target=y positive=yes domain=marketing difficulty=advanced focus="post-outcome target leakage on the 'duration' column and severe class imbalance"
```

### Handling Missing or Ambiguous Arguments

- **If `$ARGUMENTS` is empty or lacks a dataset source:** Do not guess a dataset. Ask the user for:

1. The **direct raw CSV URL** (preferred) or canonical dataset ID/URL (UCI, OpenML, Hugging Face, ProPublica).
2. Optionally, the **target column** (`target=`), **positive class** (`positive=`), and **catalog tags** (`id=`, `domain=`, `difficulty=`).

- **If a canonical repository URL contains multiple variants** (e.g., 20-column raw UCI `GermanCredit` vs. 62-column R `caret` dummy-encoded export): Prefer the cleanest un-dummified canonical CSV and explicitly state which variant was pinned.
- **If the upstream URL is a moving branch** (e.g., `.../master/penguins.csv`): Resolve it to an immutable commit or version URL before pinning, and say which commit was pinned.

## 2. Scope & Eligibility Gate

Before generating files, verify that the candidate dataset meets all application constraints:

1. **Classification Only (Phase 1 Constraint):** The primary target and all entries in `modeling.targetCandidates` MUST be `binary-classification` or `multiclass-classification`. **Regression is strictly excluded** - do not onboard regression datasets or include continuous numeric variables as secondary targets, even though `TaskType` in `src/types.ts` still lists `regression`.
2. **Browser Feasibility:** Prefer tabular files between **100 and 50,000 rows** and **< 5 MB** uncompressed CSV so client-side parsing and Web Worker training remain responsive.
3. **Permissive Open Licence:** The data licence must satisfy `src/constants.ts` and `src/validate.ts`:
   - `provenance.license` is one of `ALLOWED_LICENSES`: `CC0-1.0`, `CC-BY-4.0`, `PDDL-1.0` or `ODbL-1.0`.
   - `NOASSERTION` is allowed only with a `remoteSource` (fetched by the browser and never redistributed by samata.ml), for an upstream that declares no licence.
   - `LicenseRef-Public-Domain` is reserved for `PUBLIC_DOMAIN_DATASET_ID` (`titanic-inquiry`) with `PUBLIC_DOMAIN_TRANSFORM` and `PUBLIC_DOMAIN_LICENSE_URL`; a new dataset cannot use it.
   - Record the canonical `homepageUrl`, the direct `sourceRepositoryUrl`, `licenseUrl` and attribution.
4. **Single-Table Tabular Format:** Reject multi-table relational dumps requiring joins or unstructured raw media corpora.
5. **Pinnable Source:** The CSV must be reachable at an exact, immutable HTTPS URL that returns the same bytes every time (a commit-pinned raw URL or a versioned archive path), without redirects to a different path.

## 3. Step-by-Step Execution Workflow

Work in a local checkout of the datasets repository and follow that repository's own agent instructions for branches and commits. Never push, and never create or move a tag.

### Step 1: Choose and Pin the Source

Each descriptor has exactly one of the two source kinds defined in `src/types.ts`. Both pin a commit- or version-pinned URL plus the SHA-256 (lowercase hex) and byte length of the exact bytes it serves.

- **`remoteSource`** (`RemoteCsvSource`: `url`, `sha256`, `byteLength`): the browser fetches the upstream CSV directly and samata.ml never serves it. Use it when the upstream bytes are already a clean CSV, and always when the licence is `NOASSERTION`. Its exact URL must be in `DIRECT_URLS`.
- **`buildSource`** (`BuildCsvSource`: the same three fields plus `transform`, `outputSha256` and `outputByteLength`): the samata-ml build downloads the input, applies a named transform and serves the prepared CSV from its own origin. Its exact URL must be in `BUILD_URLS`, and `transform` must be in `TRANSFORMS` (`identity`, `adult-training`, `bank-full-zip`, `german-credit-quotes`, `strip-utf8-bom`, `titanic-inquiry-counts`). Use `identity` when the input is already the final CSV; then the output pins equal the input pins.

Pin the source:

1. Download the exact URL into a scratch directory outside the repository and record its SHA-256 and byte length (for example `shasum -a 256 <file>` and `wc -c <file>`).
2. For a `buildSource`, produce the prepared output with the chosen transform's logic in `prepareSource` (`src/sources.ts`) and record `outputSha256` and `outputByteLength` from the prepared bytes.
3. A new URL means adding it to `DIRECT_URLS` or `BUILD_URLS` in `src/constants.ts` and covering it in `tests/validate.test.ts` or `tests/sources.test.ts`. A new transform means adding it to `BuildTransform` in `src/types.ts`, `TRANSFORMS` in `src/constants.ts` and the `prepareSource` switch in `src/sources.ts`, with tests in `tests/sources.test.ts`. A transform must not alter modelling data beyond the documented preparation. `acquireSource` rejects any redirect that changes the URL path; a source that needs one requires an explicit `allowedFinal` exception in `src/sources.ts` and should normally be replaced by the final URL instead.

### Step 2: Profile the Exact Pinned Bytes

Profile the bytes the browser will actually parse — the `remoteSource` bytes, or the prepared `buildSource` output — never a re-saved or hand-edited copy:

1. Record byte size, row count, column count, ordered headers, missing values per column and target class counts for the datasheet.
2. Verify every count directly against those bytes; do not copy row counts or missing counts from secondary sources.
3. Delete the scratch copy when done; it must never enter the repository.

The samata-ml build repeats this profile and fails on any mismatch, but only after a release exists, so a mistake caught there costs a further release.

### Step 3: Run the 6-Point Data Quality & Leakage Audit

Inspect the pinned bytes against these six failure modes and resolve them in the descriptor (or, for a `buildSource`, in the choice of transform):

| Audit Check                             | Common Failure Mode                                                                             | Required Resolution                                                                                                                                                                               |
| :-------------------------------------- | :---------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **1. Header Integrity**                 | Raw exports place descriptive metadata on the first row or use unsuitable column names.         | Descriptor column names must match the pinned CSV headers exactly and in order. Prefer a cleaner upstream; otherwise use a `buildSource` transform and record it in `provenance.transformations`. |
| **2. Target Leakage & Duplicates**      | The dataset includes duplicates of the target, proprietary risk scores or post-outcome metrics. | Add each leaking column to the affected `targetCandidates[].leakyColumns` as `{ column, reason }`.                                                                                                |
| **3. Disguised Missing Values**         | Measurements use values such as `0` as sentinels, or missing tokens contain whitespace.         | Add raw tokens to `missingValueTokens` and domain-invalid sentinels to the column's `implicitMissingValues`.                                                                                      |
| **4. High-Cardinality PII & Bloat**     | Raw files retain row IDs, names or fields that should not be model inputs.                      | Set identifiers to `role: 'identifier'`; set protected or sensitive attributes to `sensitive: true`. Do not add columns that are absent from the source.                                          |
| **5. R / Caret Pre-Encoding Artifacts** | Mirrors use inconsistent names or pre-dummified categorical columns.                            | Prefer clean, un-dummified canonical CSVs and verify every descriptor column name against the exact pinned header. Record curation in `provenance.transformations`.                               |
| **6. Data-to-Descriptor Drift**         | Authored counts or missing values disagree with the CSV.                                        | The samata-ml build computes statistics and missing counts from the pinned bytes; resolve any build validation error in the descriptor or source pin.                                             |

### Step 4: Author `datasets/{id}/descriptor.ts`

Export the descriptor as `default { … } satisfies AuthoredDatasetDescriptor`, importing the type from the package's own `src/types.ts`:

```ts
import type { AuthoredDatasetDescriptor } from '../../src/types';
```

Follow `datasets/iris/descriptor.ts` as the worked example. The authored schema consists of:

- Dataset identity and copy: `id` (equal to the directory name, kebab-case), `name`, `tagline`, `description`, `domain`, `difficulty` and `tags`.
- Exactly one of `remoteSource` or `buildSource`, as pinned in Step 1.
- Optional `missingValueTokens` (empty strings are always treated as missing).
- `modeling.defaultTarget` and `targetCandidates`; candidates have a classification `taskType`, a string `positiveClass` when binary, a description and optional `leakyColumns` entries containing a column and reason.
- `columns` with exact `name`, `displayName`, `description`, `dataType`, `role` (`feature` or `identifier`), and applicable `sensitive`, `unit`, `implicitMissingValues` and `valueLabels` fields.
- `provenance` with `homepageUrl`, `sourceRepositoryUrl`, `retrievedAt`, `license`, `licenseUrl`, one-sentence `attribution`, `yearPublished`, `creators` and `transformations`.
- Verified `references` and optional `ethicsWarnings`.

Use only these task types: `binary-classification` and `multiclass-classification`. Apply the licence rules of Section 2. Integer-coded classes are categorical and need `valueLabels`. `dataType` must match the profile of the pinned bytes or a generator-approved override (`text` always; `categorical` over elected `numeric` or `boolean`). `implicitMissingValues` is allowed only on `numeric` and `categorical` columns. Do not add `rowid` or any other column that is not present in the source.

Declare `implicitMissingValues` only when the source documents a value as unknown, not recorded or not applicable, or when it is impossible for the measured quantity. Keep observed undocumented category codes as categories with labels; drop labels for codes absent from the CSV. A value cannot be both implicit-missing and labelled.

The samata-ml build derives the catalogue, per-column missing counts, dataset statistics and versioned file URLs from the descriptor and the pinned bytes. Do not author generated values in the descriptor.

Register the dataset in the package:

1. Import the descriptor in `src/catalogue.ts` and add it to `descriptors`, keeping id order.
2. Add the id, in order, to `IDS` in `tests/catalogue.test.ts` and update that test's dataset count.

### Step 5: Research & Author `datasets/{id}/datasheet.md`

1. **Reuse Existing Public Dataset Cards First:** Search for existing public dataset cards or official documentation on the **Hugging Face Hub**, **UCI Machine Learning Repository**, **OpenML**, **Papers With Code**, and seminal papers. Adapt verified variable definitions, collection procedures, and documented caveats rather than inventing descriptions from scratch.
2. **Synthesize Four Transparency Standards:** Structure `datasheet.md` to satisfy:

- [Hugging Face Dataset Cards](https://huggingface.co/docs/hub/en/datasets-cards) (YAML frontmatter + structured sections)
- [Datasheets for Datasets](https://casrai.org/guides/datasheets-for-datasets) (Gebru et al., 2021 lifecycle coverage)
- [Google Research Data Cards Playbook](https://sites.research.google/datacardsplaybook/) (purpose, provenance, human attributes, fit-for-purpose guidance)
- [Open Trusted Data Initiative (OTDI) Dataset Requirements](https://the-ai-alliance.github.io/open-trusted-data-initiative/dataset-requirements/) (verifiable lineage, open licensing, PII/privacy check, quality metrics)

3. **Require Linked Source Attribution:** Include clickable Markdown links (`[Source Title](URL)`) inline where facts or caveats are cited, and list every public dataset card, repository, and paper consulted in **Section 8**. For CC BY 4.0 data, the datasheet and `provenance` carry the attribution and change notice that samata.ml must keep available.
4. **Synchronize Numbers:** Ensure every count, class distribution, licence string and URL in `datasheet.md` matches the descriptor and the profile of the pinned bytes.
5. **Explain Delivery:** For a `remoteSource`, state that loading the sample needs an internet connection because the browser fetches it from the upstream URL.
6. Follow the shared Markdown compiler rules (required by samata-ml's `bun run build` markdown-to-HTML `<dialog>` datasheet pipeline and its `bun run content:check`): use one leading `# Title`, no raw HTML, no relative links or images, and external links only.

#### Required `datasheet.md` Template

```markdown
---
pretty_name: '{Dataset Name}'
task_categories:
    - tabular-classification
task_ids:
    - '{binary-classification | multiclass-classification}'
license: '{SPDX or Canonical License Identifier}'
size_categories:
    - '{e.g., n<1K | 1K<n<10K | 10K<n<100K}'
source_datasets:
    - '{Canonical Upstream Dataset Identifier}'
tags:
    - '{domain}'
    - '{difficulty}'
---

# {Dataset Name}

**Domain:** {Domain} | **Difficulty:** {Difficulty} | **Task:** {Binary / Multiclass Classification} | **Rows:** {rowCount} | **Columns:** {columnCount} | **License:** [{License}]({License URL})

## 1. Dataset Summary & Motivation

- **Overview:** Concise 2-4 sentence summary of what the dataset contains and the classification problem it models.
- **Original Purpose & Creators:** Why the dataset was originally created, who created it, and any funding or institutional sponsors (with linked citations).
- **Benchmark & Pedagogical Significance:** Why this dataset is canonical in machine learning or algorithmic fairness literature and what specific modeling concepts it teaches.

## 2. Dataset Structure & Composition

- **Unit of Observation:** What each row represents (e.g., a flower specimen, an individual loan applicant, a marketing phone call).
- **Classification Target(s) & Class Distribution:**
  - **Default Target:** `{defaultTarget}` (`{binary-classification | multiclass-classification}`), positive class encoding (if binary), and exact class counts/percentages matching `descriptor.ts`.
  - **Alternative Classification Target(s):** Any valid secondary classification targets in `targetCandidates` (if applicable).
- **Feature Schema Summary:** Table or grouped summary of predictor variables, data types, measurement units, and coded categorical `valueLabels`.
- **Excluded Columns (Identifiers & Leakage Controls):** Explain identifiers and each target candidate’s leaky columns, including the reason for exclusion.

## 3. Provenance, Collection Process & Sampling Frame

- **Upstream Lineage:** Exact lineage from the original data collection to the pinned source CSV (and, for a build source, its transform), linking to both the [Canonical Homepage]({homepageUrl}) and [Source Repository]({sourceRepositoryUrl}).
- **Acquisition Method:** How, when, and by whom measurements or administrative records were collected.
- **Population & Sampling Frame:** Geographic, demographic, and temporal boundaries of the sample, plus known sampling gaps or selection filters.

## 4. Preprocessing, Cleaning & Data Quality Audit

- **Upstream Transformations:** Filtering, discretization, or encoding changes introduced by dataset creators or repository mirrors (e.g., UCI vs. OpenML vs. R package exports).
- **Missing Data Profile:**
  - **Explicit Missingness:** Total missing cells, affected columns, and raw missing tokens (`NA`, `?`, empty strings).
  - **Disguised / Implicit Missingness:** Domain-invalid sentinel values (e.g., `0` for physiological lab values) documented in `implicitMissingValues`.
- **Known Formatting & Modeling Traps:** Non-standard headers, whitespace padding, pre-encoded dummy variables, or extreme class imbalance.

## 5. Recommended Uses & Fit-for-Purpose Guidance

- **Recommended Pedagogical Classification Workflows:** Specific classification algorithms (e.g., Logistic Regression, Decision Trees, Random Forests, k-NN, SVM), preprocessing steps (imputation, scaling, one-hot encoding), and evaluation metrics (e.g., Accuracy, Precision/Recall, F1-score, ROC-AUC) suited to this dataset.
- **Out-of-Scope & Inappropriate Uses:** Concrete reasons why models trained on this dataset must not be deployed in production or used to draw causal conclusions (e.g., historical cohort drift, proxy labels, non-representative sampling).

## 6. Ethical Considerations, Privacy & Fairness Analysis

- **Sensitive & Protected Attributes:** Identification of demographic or proxy columns (`sex`, `race`, `age`, etc.) and how they are encoded.
- **Privacy & PII Assessment:** Confirmation that direct personal identifiers are either absent or marked excluded (`identifier`), and assessment of re-identification risk.
- **Documented Biases & Representational Harms:** Structural, historical, or measurement biases documented in peer-reviewed audits (with inline links to studies).
- **Recommended Fairness Audits:** Concrete subgroup disparity checks learners should inspect in the UI (e.g., comparing false positive rates or selection rates across demographic subgroups).

## 7. Distribution, Licensing & Maintenance

- **Licence & Redistribution Terms:** Exact licence name, link to licence text, and confirmation of open redistribution rights (or, for `NOASSERTION`, that the CSV is fetched from the upstream and never redistributed).
- **Maintenance & Versioning:** Static educational snapshot status, upstream version/date, the pinned commit or version, and how known errata are documented.

## 8. Sources, Public Dataset Cards & Academic References

- **Public Dataset Cards & Repositories Consulted:**
  - [{Public Dataset Card or Repository Title}]({URL}) - Note what metadata, schema details, or caveats were adapted or verified from this source.
- **Seminal Papers & Fairness Audits:**
  - [{Paper Title}]({URL}) - {Authors} ({Year}). {Full citation matching the descriptor reference}.
```

### Step 6: Validate in the Datasets Repository

1. Run `bun run check` (`tsc --noEmit && bun test`). It type-checks the descriptor, runs `validateAuthoredDescriptor` on every descriptor against its directory name, and enforces the layout (no data files, only `descriptor.ts` and `datasheet.md` per dataset, catalogue ids equal to directory names).
2. Run `bun run verify:sources`. It needs network access: it downloads every pinned source into a temporary cache, checks each input SHA-256 and byte length and, for build sources, applies the transform and checks the output pins. Every line must read `ok <id>`.
3. Fix any failure in the descriptor, pins, constants or datasheet and rerun both commands.

### Step 7: Prepare the Release

A new dataset is a **minor** release under the SemVer rules in `README.md`:

1. Bump the minor version in `package.json` (for example `1.0.0` → `1.1.0`).
2. Add a matching `## <version>` section to the top of `CHANGELOG.md` naming the new dataset and any new URL or transform.
3. Update the install example in `README.md` to the new tag.
4. Commit the descriptor, datasheet, catalogue, constants, tests and release files together, then rerun `bun run check`.
5. Do not tag or push. Hand the maintainer the commit and ask them to create the annotated tag `v<version>` matching `package.json` and push it. Tags are never moved; a mistake found later is a new release.

### Step 8: Consumer Check in samata-ml

Once the maintainer has published the tag, follow the upgrade procedure in samata-ml's `specification/sample-datasets.md` §8 in a samata-ml session worktree, following samata-ml's own Git workflow:

1. Before changing anything, run `bun run build` and save a SHA-256 listing of every file under `dist/datasets/` as the baseline.
2. Change the `@samata-ml/datasets` tag in `package.json` to `github:samata-ml/datasets#v<version>` and run `bun install`.
3. Run `git ls-remote https://github.com/samata-ml/datasets refs/tags/v<version>` and check that the 7-character ID in the `@samata-ml/datasets` entry of `bun.lock` starts the printed tag object ID (the line without `^{}`), and that the entry carries a `sha512-` integrity hash.
4. Run `bun run build`. It validates the descriptor against the real CSV, profiles it, compiles the datasheet and writes `dist/datasets/index.json` and `dist/datasets/{id}/`. Compare a new SHA-256 listing of `dist/datasets/` with the baseline: a minor release adds the new dataset's files and changes the catalogue and generated descriptors, but must not change any existing prepared `data.csv`.
5. Run `bun run check` and `bun run content:check`.
6. Update the consumer's fixed expectations of the sample set: the id lists, targets and pins in `tests/sample-datasets-content.test.ts`, and the sample table in `specification/sample-datasets.md` §6.
7. For a `remoteSource`, also add the exact URL to the CSP `connect-src` directive in `public/_headers`, and, if an end-to-end test loads the sample, add its URL and SHA-256 to `sources` in `tests/fixtures/sample-dataset-downloads.ts`.

## 4. Definition of Done

Do not finish until all checks pass:

- [ ] `datasets/{id}/descriptor.ts` and `datasets/{id}/datasheet.md` exist in the datasets repository, and no data file was added anywhere in it.
- [ ] The descriptor imports `AuthoredDatasetDescriptor` from `../../src/types`, type-checks, and declares only binary or multiclass classification targets.
- [ ] The descriptor has exactly one of `remoteSource` (URL in `DIRECT_URLS`) or `buildSource` (URL in `BUILD_URLS`, transform in `TRANSFORMS`, output pins), each with a commit- or version-pinned URL, SHA-256 and byte length; any new URL or transform is covered by tests.
- [ ] The licence satisfies `ALLOWED_LICENSES`, or the narrow `NOASSERTION` (remote only) rule.
- [ ] Descriptor column names match the pinned CSV headers exactly and in order; counts in the datasheet come from a profile of the exact pinned bytes.
- [ ] Leakage is recorded on affected target candidates, identifiers use the identifier role, and sensitive columns are marked.
- [ ] `datasheet.md` contains front matter and all eight sections, has verified linked sources, and follows the shared compiler rules: no raw HTML, no relative links or images, one leading `# Title`, and external links only.
- [ ] The dataset is registered in `src/catalogue.ts` and `tests/catalogue.test.ts`.
- [ ] `bun run check` and `bun run verify:sources` pass in the datasets repository.
- [ ] `package.json`, `CHANGELOG.md` and `README.md` carry the new minor version, the work is committed, and the maintainer has been asked to create the annotated tag `v<version>`.
- [ ] After the tag exists, the samata-ml upgrade check passes: lockfile ID and `sha512-` hash verified, `bun run build` output compared with the baseline, and `bun run check` and `bun run content:check` pass, with the CSP and E2E pin updated for a browser-direct source.
