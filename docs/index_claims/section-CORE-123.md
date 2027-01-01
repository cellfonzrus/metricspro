# section CORE-123 is claimed

kind: section
subject: CORE-123
branch: claude/ai-model-per-purpose
pr: 1028
claimed: 2027-01-01
title: Which model answers a purpose is a declared fact with one home

Delete this file in the pull request that lands CORE-123. While it exists, the collision
gates treat CORE-123 as taken, and another branch claiming it writes a DIFFERENT file at
this path, which conflicts in git instead of merging silently.
