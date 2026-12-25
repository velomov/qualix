# Security policy

## Supported versions

All packages of this repository are released together with one version. Security fixes go into
the latest minor version only.

| Version | Supported |
|---------|-----------|
| 0.3.x   | yes       |
| < 0.3   | no        |

## Reporting a vulnerability

Please **do not open a public issue**. Report it privately on GitHub:
[Report a vulnerability](https://github.com/velomov/qualix/security/advisories/new)
(repository page > *Security* > *Report a vulnerability*).

Include the affected package and version, how to reproduce the problem, and what an attacker
gains. The discussion stays private until a fix is available; the advisory is then published and
credits you, unless you prefer otherwise.

## What counts as a vulnerability

Qualix runs the commands written in its configuration. That is its purpose, not a vulnerability:
whoever controls `qualix.yaml`, a plugin, or the scripts and sources the tasks use can execute
code as the user running qualix. Do not run it on a project you do not trust.

Getting past the limits around that is a vulnerability, for example in `qualix-web`: running a
task without the operator role, changing the configuration without the admin role, any access
without a login when one is required, reading secrets or files that are not exposed on purpose.
The [trust boundary of qualix-web](qualix-web/README.md#trust-boundary) says who can do what.
