# Security policy

MigrationLab is a local research tool that runs database migrations against disposable databases. It is not designed for production databases or for running SQL from people you do not trust.

## Supported versions

| Version | Security fixes |
|---|---|
| The latest commit on `main` | Yes |
| Anything older | No |

There is no release yet.

## Report a vulnerability

**Please do not open a public issue, discussion or pull request for a suspected vulnerability.**

1. Open this repository's **Security** tab on GitHub and choose **Report a vulnerability**. Only you, the maintainers and anyone they invite can see the report. GitHub's [reporting guide](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability) shows the steps.
2. If you cannot use that button, open an issue that says only that you need a private way to report a security problem. Do not include any details.

Include:

- the version or commit, operating system and Python version
- what an attacker could do, and what access they would need
- the smallest steps that reproduce it
- a suggested fix, if you have one

## Scope

**In scope**

- SQL from a plan reaching a database outside `migproto_run_*`, a non-local host, or the machine running the tool
- the local UI exposing files or run records it should not, or accepting anything that changes state
- credentials or private data leaking into run records, exports, logs or model prompts
- unsafe handling of plan files, model replies or recorded runs, such as path traversal or code execution
- vulnerabilities in this project's scripts or workflows

**Out of scope**

- Saleor, PostgreSQL, Docker, model servers and other dependencies. Report those to their own projects, but do tell us if the way MigrationLab uses one creates the problem.
- the documented local defaults for the disposable Saleor setup, such as the `saleor` database password. They are not secrets.
- a wrong migration verdict with no security impact. Open a normal issue.

## Known limits

- **The SQL guard is not a sandbox.** It checks the target and rejects a list of known dangerous statements. SQL can be written to get past such a list, and it runs with the database container's administrative role. Read every plan first, and run plans you do not trust only on a disposable machine with nothing valuable on it.
- **The UI has no login.** Keep it on `127.0.0.1`, its default address.
- **Optional services receive data.** If you configure a model endpoint or Langfuse tracing, prompts and replies are sent there.

A guard bypass that stays inside the disposable database is a known limit. A private report is still welcome. One that escapes it is a vulnerability.

## Reproduce safely

- Use only your own machine, the project's local containers and made-up data.
- Never test against production databases, other people's systems, hosted demos or shared clusters.
- Stop once you have shown the problem. Do not read, change or keep data that is not yours.

## Redact evidence

Before sending logs, run records, screenshots or database output, remove:

- passwords, API keys, tokens and connection strings
- real customer rows, names and email addresses
- usernames, home directory paths, hostnames and private endpoints

Say what you removed. If a real credential was exposed, revoke it first and do not include it in the report.

## What happens next

1. The maintainer reviews the report privately and may ask questions.
2. If it is confirmed, the fix is prepared privately, and you can be invited to review it.
3. The fix is released with an advisory covering affected versions, impact and any workaround. You are credited if you want to be.
4. If it is not accepted, you get the reason.

This is a small project and does not promise response or fix times. Please keep the details private, and do not publish exploit code, until a fix or advisory is out. If you plan to disclose on a particular date, say so in the report so it can be coordinated.
