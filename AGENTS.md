# Repository Instructions

Tashan is a public collection of skills and instructions for coding agents. This file covers work on this repository only. It is not part of the collection.

- Write in American English. Only the project name and the proverb in the README may use Chinese text.
- Put each skill in `skills/NAME/`. Follow the [Agent Skills specification](https://agentskills.io/specification). Make the skill self-contained, because users can install one skill without the others.
- Keep private hosts, private project names, personal paths, email addresses, and credentials out of every file.
- Put deterministic behavior in a script with tests. Use only the Python standard library, and support Python 3.9.
- Name a workflow skill as a plain verb and a concrete object in lowercase kebab-case, such as `converge-ci`. Add a qualifier only when it helps users tell likely tasks apart. Name a skill that drives one tool after that tool. Do not add a `-skill` suffix.
- Add each new skill to the table in `README.md`. Add its test command to `.github/workflows/ci.yml`.
- Run `python3 -B tests/test_repository.py` and the tests of each changed skill before you commit.
