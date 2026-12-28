# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.2.x | Yes |
| < 0.2.0 | No |

## Reporting a vulnerability

Do not open a public issue for a security problem. Report it privately through [GitHub Security Advisories](https://github.com/lw-xiong/blood-anything/security/advisories/new) or email lwx.src@gmail.com.

Include the version, a reproduction, and the impact you expect. You should get a reply within 7 days.

## Trust model

Blood Anything runs the target project with your permissions to record behavior and held-out inputs. There is no sandbox. Python recording runs in a subprocess worker, and every external command (adapter, Node, workload, Blood) has a configurable timeout, but the code still has your user's access. Only run Blood Anything on code you trust, in a copy of the project, with test data.

Recordings in `.blood-anything/state.json` and generated tests in `blood/port_tests.blood` contain input values and outputs from your code. Review them for secrets or private data before sharing the repository.

Generated Blood files are ordinary source code. Review them before building or shipping them. Blood itself is early pre-alpha and its ownership checker has known gaps. Do not ship generated ports to production without review.
