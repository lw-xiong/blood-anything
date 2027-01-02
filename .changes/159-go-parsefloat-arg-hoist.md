### fix: evaluate Go ParseFloat argument once outside try
- Hoist ParseFloat argument to a local so inner bounds checks do not pollute catch exhaustiveness.

