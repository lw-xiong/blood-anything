### improvement: draft Go compound assignments on maps and slices
- Parse augmented assignments and increments/decrements targeting subscripts (`m[k]++`, `m[k] += v`, `xs[i] -= v`) and lower them to typed map/list updates.

