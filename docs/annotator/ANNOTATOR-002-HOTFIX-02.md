# Annotator 002 Hotfix 02 — Windows validation candidate

Retains Hotfix 01 process isolation and cleanup. Adds Windows system DPI awareness before Tk creation, reserved root grid navigation and slider rows, scrollable sidebar and readonly combobox contrast. Annotation storage and taxonomy logic unchanged.

Development evidence: recovered Linux virtual-display run, 29 passed in 61.22s. Earlier runs had display interruption/timeouts. Simulated Tk scaling is not native Windows DPI validation. Actual 250% display acceptance, minimize/restore, database compatibility and CI remain pending. No new dependencies.

Install only after backing up Hotfix 01 source and annotation database. Replace the two Python files and add these two documentation files. Roll back by restoring the two backed-up Python files and removing these two documentation files. Do not restore the database unless necessary and after preserving any newer annotations.
