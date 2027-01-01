# Reserved numbers (index §CORE-120)

A file here says that an **unmerged branch** has taken an index section id or a migration number.

    backend/number_claims.py section core claude/<your-branch> "<what you are building>"
    backend/number_claims.py migration -   claude/<your-branch> "<what you are building>"

Each command READS the free number and WRITES the claim in one step.

## The lifecycle, and the part that is easy to get wrong

1. Run the allocator. It writes one file here.
2. **Push that file to `main` in its own pull request, before you start the work.** It is one file
   and needs no review.
3. Do the work on your branch.
4. **Delete the claim in the pull request that lands the section or the migration.**

★ **Step 2 is the whole mechanism, and the first draft of this said "commit it in your first
commit", which reserves nothing.** A claim sitting on your branch is exactly as invisible to the next
branch as the register line was — both branches would take the number and no path would ever
conflict. The claim has to be on `main` for the next allocator to see it.

If two branches race, both open a claim pull request and the second to merge gets an add/add conflict
on one path. That is loud, which is the point: two identical register lines would have merged into one
and told nobody. **The difference in the bytes IS the mechanism.**

## What the gates report

A claim whose subject has LANDED (the pull request that landed it should have cleared it), one that
names no branch, one whose body names a different subject from its filename, one that cannot be read,
and one older than fourteen days — an abandoned branch must not hold a number for ever.

## The cost, stated

One extra trivial pull request per numbered change. Nothing cheaper makes an intention visible before
a merge without asking a build gate to make a network call.
