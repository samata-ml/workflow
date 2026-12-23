# Third-party redistribution inventory

The `samata-ml/workflow` release distributes project source, documentation, configuration, templates and synthetic test fixtures. The project's original material is covered by the [Apache License 2.0](LICENSE). The release excludes private workflow records, captured evidence and any material whose origin or redistribution terms have yet to be verified.

## Development and verification tools

| Dependency                                                          | Licence                                                                               | How it is used                                                                                                          |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| Prettier 3.10.1, pinned in [package-lock.json](package-lock.json)   | [MIT](https://raw.githubusercontent.com/prettier/prettier/3.10.1/LICENSE)             | Installed separately for formatting and verification. The source release includes the package reference and lock entry. |
| dprint Markdown plugin 0.29.0, pinned in [dprint.json](dprint.json) | [MIT](https://raw.githubusercontent.com/dprint/dprint-plugin-markdown/0.29.0/LICENSE) | Downloaded separately by dprint for Markdown formatting. The source release includes the plug-in URL and checksum.      |

Git, Bash, Bun, Node.js/npm, Python, dprint, Ruff and Zig are externally installed tools. The repository contains workflow and configuration for their use. Their executable files and installed dependencies are outside the source release.

Keep the licence and attribution supplied by the upstream project with any third-party material added to the release. Review its terms before redistributing it.

## Community files

| Material                                                                                      | Licence                                                   | How it is used                                                                                                                                                |
| --------------------------------------------------------------------------------------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Contributor Covenant 2.1, <https://www.contributor-covenant.org/version/2/1/code_of_conduct/> | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | The text of `CODE_OF_CONDUCT.md` and its template copies, with only the enforcement contact changed. The Covenant's own Attribution section is kept verbatim. |
