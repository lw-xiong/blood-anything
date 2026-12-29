### feat: draft Perl arrayref foreach loops and array shape guards

- Perl drafts translate `for/foreach my $x (@$xs)` into Blood list iteration and skip `die ... unless ref($xs) eq 'ARRAY'` harness guards when inferring list argument types.
