# Proposals

The query language is a promise: from 1.0 on, a query keeps giving the same result. So a change to it is written down before it is
built, while it is still cheap to change. One page is enough.

**What needs one:** a verb, function, operator or option; a type; a different result for a query that works today; a new error where
there was a result. **What does not:** a bug, where kj does not do what [the reference](../language.md) says; speed; the text of messages.

## How it goes

1. Open an issue of the kind "Change to the language", or go straight to step 2 if you are sure.
2. Copy the template below to `docs/proposals/NNNN-a-few-words.md`, with the next free number, and send it as a pull request.
3. We discuss it there. Merged means accepted, and it may be built. A proposal that is turned down is merged as well if the reasons are
   worth keeping, with the status "declined".
4. The change that builds it sets the status to "done in VERSION", and moves what it promises into the reference.

Until 1.0 the maintainer decides. The question is always the same: does it make a query easier to get right, and can we keep it?

## Template

```markdown
# NNNN: A few words

Status: proposed | accepted | declined | done in VERSION

## What you cannot say today

A real question about real data, and the best query for it so far.

## The change

What it looks like, with an example: the input, the query and the exact output.

## The corners

What it does with null, with an empty input, with each type it accepts, at the limits of a number, and what is an error.
What order rows come out in, if it touches rows.

## What it breaks

Queries that work today and would not, or would give something else. "Nothing" is a fine answer.

## What else was considered

How SQL, Polars or DuckDB do it, and why this is the same or different.
```

There are none yet.
