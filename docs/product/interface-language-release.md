# Interface language release

English remains the default interface language. Users may explicitly choose Spanish from the public website, sign-in screen and workspace settings. The choice is stored in a secure, HttpOnly cookie; browser language alone does not change it.

This release does not launch Spain or the United Kingdom. Registration, contracts, subscription pricing, patient billing currency (USD), access controls and clinical capabilities keep their existing US scope. Spanish number/date presentation does not convert currency. ISO date controls and numeric protocol values remain stable.

Authored client information, questionnaire questions/answers and accepted contract snapshots are not automatically translated. Contract offers remain in English and their digest must be identical across interface languages. The Spanish interface catalog needs ongoing editorial review; it is not a certified translation of clinical or legal material.

PO and compiled MO catalogs ship in the application. No external translation service or inference calls are added. Validate catalogs with `python -m ops.check_translations`; run the localization regression suite and existing deployment checks. Release only through the main GitHub Actions pipeline.
