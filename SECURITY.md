# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.1.x | Yes |
| < 0.1.0 | No |

## Reporting a vulnerability

Do not open a public issue for a security problem. Report it privately through [GitHub Security Advisories](https://github.com/lw-xiong/blood-anything/security/advisories/new) or email lwx.src@gmail.com.

Include the version, a reproduction, and the impact you expect. You should get a reply within 7 days.

## What Blood Anything runs

`bleed` profiles a workload command and `transfuse` imports project code. Both execute the target project with your permissions. Only run Blood Anything on code you trust, in a copy of the project, with test data.

Generated Blood files are ordinary source code. Review them before building or shipping them. Blood itself is early pre-alpha and its ownership checker has known gaps. Do not ship generated ports to production without review.
