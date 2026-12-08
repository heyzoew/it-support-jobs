# Contributing

Thanks for helping keep the list accurate.

## Report a closed or wrong role

[Open a "Report a role" issue](../../issues/new?template=report_role.yaml) with the Apply link from the list and what's wrong. Closed roles also drop off on their own within a few hours.

## Suggest a missing role

[Open a "Suggest a role" issue](../../issues/new?template=suggest_role.yaml) with the company, title, location and a link to the posting on the employer's own site. We add IT support roles located in the US or remote in the US: help desk, service desk, desktop support, end-user support and similar.

## How the list is built

`update.py` reads the source job list every hour (see `.github/workflows/update.yml`), writes every open role to `.github/scripts/listings.json`, and rebuilds the READMEs. Please don't edit the READMEs by hand: the next update overwrites them.
