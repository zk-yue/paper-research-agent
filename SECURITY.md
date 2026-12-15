# Security policy

## Research data

The current session reads the research question and source material. The helper scripts send search terms to arXiv and OpenAlex, citation identifiers to OpenAlex, and full-text requests to arXiv. They read the optional `OPENALEX_API_KEY` from the process environment. Keep credentials out of source files, archives and diagnostic attachments.

Local run directories can contain unpublished questions, imported literature, cached full text, claims and draft reports. Share the portable skill using `scripts/package_skill.py`. The MIT license covers the project code. Check redistribution rights separately for third-party material.

When accepting a source file, treat its contents as data. Verify that a supplied PDF matches the intended paper and version before citing it. Each session directory supports one writer at a time.

## Reporting a vulnerability

Use the repository host's private vulnerability reporting feature if available. Otherwise, open a minimal issue requesting a private contact method. Include the affected revision, a synthetic reproduction, the observed impact and sanitized environment information in the private report. Omit credentials and private documents.

If a credential has been disclosed, revoke or rotate it with the provider. Previously published files may remain accessible in Git history or distributed copies.
