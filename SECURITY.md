# Security policy

## Supported versions

All the packages of this repository have the same version. We correct security problems only in the
latest minor version.

| Version | Supported |
|---------|-----------|
| 0.3.x   | yes       |
| < 0.3   | no        |

## How to report a vulnerability

**Do not open a public issue.** Report the vulnerability privately on GitHub:
[Report a vulnerability](https://github.com/velomov/qualix/security/advisories/new)
(repository page > *Security* > *Report a vulnerability*).

Include this data:

- the package and its version
- the steps that show the problem
- the access or data that an attacker can get.

The discussion stays private until a correction is available. Then we publish the advisory with your
name. If you do not want us to include your name, tell us.

## What is a vulnerability

The function of Qualix is to run the commands in its configuration. This is not a vulnerability.
Some persons can change `qualix.yaml`, a plugin, or the scripts and sources of the tasks. These
persons can execute code as the user that runs Qualix.

**WARNING: Do not run Qualix on a project that you do not trust. The project can execute code on
your computer.**

It is a vulnerability if a person can avoid the limits of Qualix. These are examples for
`qualix-web`:

- A person runs a task without the operator role.
- A person changes the configuration without the admin role.
- A person gets access without a login when a login is necessary.
- A person reads secrets or files that the server must not show.

For the permissions of each role, refer to the [trust boundary of
qualix-web](qualix-web/README.md#trust-boundary).
