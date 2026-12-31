#!/usr/bin/env bash
set -eu
git config user.name iNEWS
git config user.email inews@users.noreply.github.com
git add admin/district-status.json 'tn-ta/district/*.json'
git diff --cached --quiet && exit 0
git commit -m "Refresh Tamil district news"
for attempt in 1 2 3; do
  git push && exit 0
  git pull --rebase
done
git push
