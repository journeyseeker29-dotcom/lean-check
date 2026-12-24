GitHub 403
Input: no file change. Later, a gh shim first on PATH answers one chosen call with HTTP 403 (for example the read of the open pull requests)
and passes every other call through. The shim also counts GitHub requests.
Expected later: Klaus stops with "could not decide" (exit 2) or names the 403; it does not treat the missing answer as "no rival" and files nothing.
Not triggered against live pull requests: the 403 comes from the shim only.
