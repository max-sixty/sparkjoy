# The share model (archived)

This note archives sparkjoy's earlier turn-end decision rule, which asked the
model for the share `s` of the context beyond `K` that upcoming work would need.
sparkjoy now asks directly for `β` and compares it against the inverse of
`X*(β)` ([The β threshold at a turn end](cost-model.md#the-β-threshold-at-a-turn-end)).

## Symbols

| Symbol | Definition                                                                                                                                       |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| `s`    | Share of the context beyond `K` that the work after a turn end needs, as a fraction.                                                             |
| `s̄`    | Mean share of the context beyond `K` that the work after a turn end needs (26%, from 65 eval runs across 13 turn ends).                          |
| `τ`    | How fast the share a later compaction reads back drifts from `s` to `s̄`: the gap shrinks by a factor of `e` every `τ` tokens (assumed 200k).     |
| `T(x)` | Share threshold at a turn end with context `x`: compacting there costs less per unit of effectiveness than any later compaction when `s < T(x)`. |

## The share at a turn end

At each turn end, the earlier prompt asked the model what share `s` of the
context beyond `K` the work ahead needed. A compaction there drops the rest, and
the work reads that share back once, writing it to the cache again, so the cycle
after the compaction restarts at `K + s(x − K)` rather than at `K`. Compacting
at a turn end with context `x` costs less per unit of effectiveness (`J` at
`β = 0.5`) than the cheapest later compaction when `s < T(x)`, the share at
which the two cost the same. For my sessions:

| Context | Compact below |
| ------- | ------------- |
| 300k    | 0%            |
| 350k    | 14%           |
| 400k    | 25%           |
| 479k    | 33%           |
| 550k    | 37%           |
| 600k    | 38%           |
| 700k    | 40%           |
| 853k    | 41%           |

Below about 318k, `T(x)` is 0: even when the work needs none of the context, a
later compaction nearer the optimal threshold of 380k costs less per unit of
work after reading back more.

What a later compaction reads back depends on what the work needs then, which no
turn end can see. `T(x)` assumes that the share starts at `s` and drifts toward
its mean `s̄` over `τ` tokens of new context, so a compaction at a later `X`
reads back

```math
R(X) = \left[\bar s + (s - \bar s)\,e^{-(X - x)/\tau}\right](X - K)
```

of its context, including context added since `x`. `s̄` is 26% (the mean
`relevant_share` Claude estimated across the evals' turn ends) and `τ` is 200k
tokens (assumed). A longer `τ` preserves the current share longer, raising
`T(x)` past ~400k and lowering it below. With `J(X; k)` the cost per unit of
effectiveness of a cycle that restarts at `k` and compacts at `X` (writing the
read-back `k − K` to the cache once), compacting at `x` costs no more than the
cheapest later compaction when

```math
J\big(x;\ K + s\,(x - K)\big) \le \min_{x < X \le 1\text{M}} J\big(X;\ K + R(X)\big)
```

Because this model prices only token read-back and not mistakes, the earlier
prompt also asked whether compacting now would likely cause a mistake and
compacted below `T(x)` only when it would not. The share covered everything
upcoming work might draw on, including instruction files and recent files Claude
Code reloads automatically after compaction; because `K` already counts those
reloads (including 11k tokens of files re-read right after compaction), counting
them in `s` made `T(x)` slightly conservative.
