# Security

Report vulnerabilities privately through GitHub's **Report a vulnerability**
feature. Do not post bot tokens in issues.

The bot token belongs only in a local `.env` file or a deployment secret. The
repository ignores `.env`, runtime state, and logs. Rotate a token immediately
if it is ever committed or pasted into a public channel.
