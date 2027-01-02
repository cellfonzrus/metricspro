# migration 1187 is claimed

kind: migration
subject: 1187
branch: claude/mr-bracket-screen-standing
pr: 
claimed: 2027-01-01
title: commcalc.raw_mr_retention, the landing table for the carrier's per-location retention file

Delete this file in the pull request that lands 1187. While it exists, the collision
gates treat 1187 as taken, and another branch claiming it writes a DIFFERENT file at
this path, which conflicts in git instead of merging silently.
