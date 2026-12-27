# Business rules that are checked on every input

A prototype of milestone 0.5 of the [roadmap](../../ROADMAP.md). It asks one question: what can a data engine written in
Ultra do for business rules that change often and must be defended later?

You write a rule as a function, with the values it accepts and what must always be true. Then:

1. **It is checked** on every input it accepts, not on examples: 11 million cases in about 35 milliseconds.
2. **It runs on your data** as the same machine code that was checked. A value outside the checked range is an error.
3. **It ships as one file** of about 480 KB, that contains its own source.
4. **It can prove itself.** Anyone can rebuild a program from the source inside and compare the bytes. A program whose
   machine code was changed is exposed.

## Try it

Run `make` in the project first. Linux on x86-64 only.

```console
$ cd experiments/rules
$ ./rules.py check rules/commission.ultra
holds    commission() stays within its range: all 3000003 inputs, 9 ms
holds    nobody gets more than 15% of a sale: all 3000003 inputs, 8 ms
holds    a higher tier never earns less: all 2000002 inputs, 6 ms
...

$ printf 'tier,sale\ngold,800.00\nbasic,12.34\n' > sales.csv
$ ./rules.py build rules/commission.ultra '$1 | with c = commission(tier, sale)' -o job
$ ./job sales.csv
tier,sale,c
gold,800.00,120.00000
basic,12.34,0.61700

$ ./rules.py verify job rules/commission.ultra
genuine: its source builds these exact bytes
rules:   the same as rules/commission.ultra
```

[rules/change.ultra](rules/change.ultra) compares an old rule with a proposed one, a raise from 8 to 9 % between 700 and
900. It looks harmless:

```console
$ ./rules.py check rules/change.ultra
BROKEN   nobody earns less than before
         first at tier = basic, sale = 800.00
```

## Writing a rule

```
// example: commission(gold, 800.00) = 120
// units: basic|silver|gold, dec(2) -> dec(5)
fn commission (tier: 0..2, sale: 0..1000000) -> 0..150000000 effects(pure)
  return sale * rate(tier, sale)
end

// always: a larger sale never earns less
fn larger_is_better (tier: 0..2, sale: 0..999999) -> b1 effects(pure)
  return commission(tier, sale) <= commission(tier, sale + 1)
end
```

- `units` makes a function a rule that queries can call. It gives the unit of each parameter and of the result: a list
  of words, `int`, `bool`, `date`, or `dec(n)`, a decimal that the function sees as a whole number. Here a sale of 800.00
  is `80000`.
- `always` makes a function a promise. It has to be true for all inputs in its ranges.
- `example` is one case with its result.
- `effects(pure)` is checked by Ultra: the rule depends on its inputs and nothing else. A rule that divides needs
  `effects(trap)`.
- One to three parameters. They need ranges, and the check tries all combinations, so two large amounts are too many.
- This needs the pinned UltraLang, v0.89. Later versions refuse ranges in a function, see the [roadmap](../../ROADMAP.md).

## What it showed

[test.py](test.py) repeats all of this.

| | |
|---|---|
| planted mistakes, such as a boundary off by one | 4 of 4 found, each with the first input that goes wrong |
| 40 small changes to the rule | 17 found by ranges and promises, all 40 with five examples as well |
| 200,000 sales, against the rule written again in Python | the same |
| a program with one threshold changed in its machine code | still runs, and `verify` rejects it |

So promises are not enough. A wrong rate can keep every promise, and only an example says what the rate should be.

"Checked" does not mean "correct": it means that what you wrote down holds. And `verify` proves that a program matches the
source inside it, so compare that with rules you trust, as in the last command above.

## How it works

`rules.py` copies kinkajou's engine to a temporary folder and applies `engine.patch`, which teaches it about rules. It
generates a kernel around each function that also refuses values outside the ranges. The check runs that kernel over all
inputs on all threads, and queries call the same one.

The driver is Python and the engine part is a patch because this is an experiment. Milestone 0.5 would bring both into `kj`.
When `engine.patch` no longer applies, `rules.py` says so.
