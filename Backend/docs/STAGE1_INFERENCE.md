# Stage-1 inference (browser port contract)

Normative reference: `app/ai/stage1.py`. A JS port must reproduce `golden_vectors.json` within
`1e-3` per probability. All arithmetic is IEEE-754 double (JS `number`).

## 1. Fetch and verify

1. `GET /api/v1/models/stage1/latest` returns
   `{manifest: string, signature: string, key_id: string, files: {name: string}}`.
2. Verify `signature` (base64 Ed25519) over the UTF-8 bytes of `manifest` with the **pinned**
   public key (shipped in the app build; `key_id` = first 16 hex of sha256(public key)).
3. `m = JSON.parse(manifest)`. For each `name` in `m.files`: sha256 of the UTF-8 bytes of
   `files[name]` must equal `m.files[name].sha256`, and its length `m.files[name].size`.
4. Check `sha256(lines)` = `m.sha256`, where `lines` = for each file name in sorted order,
   `name + ":" + sha256 + "\n"`, concatenated.
5. Refuse the model on any mismatch, and when `m.normalization_version` differs from the client's.

## 2. Input

`norm`: the output of normalization (AI_SPEC section 2, `normalization_version`), and `codes`:
the set of reason codes the rule engine hit on it (lexicon `m.lexicon_version`).

## 3. Features

- **N-grams** (`char_wb_v1`, range `[2, 5]`): split `norm` on U+0020, skip empty words. For each
  word `w = " " + word + " "` (iterate **code points**: `Array.from(w)`), for `n = 2..5`: stop if
  `len < n`; else emit every substring of `n` code points, left to right.
- **TF**: count n-grams found in `vocab.ngrams` (index = position in the array); ignore others.
- **TF-IDF**: `v[i] = (1 + ln(count[i])) * idf[i]`; then divide by the L2 norm of `v`
  (if the norm is 0, the vector is empty).
- **Rule flags**: `f[r] = 1` if `coef.rule_features[r]` is in `codes`, else `0`.

## 4. Scores and probabilities

- Weights: decode `coef.q_b64` (base64) to `Int8Array`, row-major `[class][feature]`;
  `W[c][i] = q[c * n_features + i] * scale[c]`.
- `z[c] = intercept[c] + sum_i W[c][i] * v[i] + sum_r rule_coef[c][r] * f[r]`
  (sum the n-gram terms in ascending feature index).
- Probability (Platt): `p[c] = sigmoid(a[c] * z[c] + b[c])`, where
  `sigmoid(x) = x >= 0 ? 1 / (1 + exp(-x)) : exp(x) / (1 + exp(x))`.
- `flagged = classes where p[c] >= thresholds[c]`; `safe = 1 - max(p)`.

## 5. Golden vectors

`golden_vectors.json`: `{tolerance, vectors: [{norm, rule_codes, raw, probabilities}]}`. The port
passes when, for every vector, `|p[c] - probabilities[c]| <= tolerance` for all classes (and `raw`
matches to the same tolerance).

The DRAFT models trained on synthetic bootstrap data are for integration only; see the metrics
report header before relying on any number.
