# Reserved numbers (index §CORE-119)

A file here says that an **unmerged branch** has taken an index section id or a migration number.

    backend/number_claims.py section core claude/<your-branch> "<what you are building>"
    backend/number_claims.py migration -   claude/<your-branch> "<what you are building>"

Each command READS the free number and WRITES the claim in one step. Commit the claim in your FIRST
commit and **delete it in the pull request that lands the section or the migration** — the collision
gates report a claim whose subject has landed, a claim that names no branch, and a claim older than
fourteen days.

**Why a file and not a smarter lookup.** A number claimed on a branch is invisible in `main`, so
reading the index harder cannot see it. Two branches claiming one number write DIFFERENT bytes to one
path here, which conflicts in git — where two identical register lines would have merged into one and
told nobody. The difference in the bytes IS the mechanism.
