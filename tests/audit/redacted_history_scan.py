"""Bounded heuristic only: count candidate secret-like assignments, NEVER output values/paths."""
import re,subprocess,json
from collections import Counter

# Scan source/config/document text blobs reachable from pinned commit; avoid binary and oversized inputs.
patterns={
 "private_key_header":re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
 "github_token_shape":re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,})\b"),
 "aws_access_key_shape":re.compile(rb"\bAKIA[0-9A-Z]{16}\b"),
 "literal_sensitive_assignment":re.compile(rb"""(?im)^\s*(?:export\s+)?(?:PROJECTX_API_KEY|TOPSTEP_API_KEY|TELEGRAM_BOT_TOKEN|OPENAI_API_KEY|GITHUB_TOKEN|AWS_SECRET_ACCESS_KEY|STRIPE_SECRET_KEY)\s*[:=]\s*["']?([A-Za-z0-9_./:+-]{18,})"""),
}
placeholder=re.compile(rb"(?i)^(?:example|sample|placeholder|your|replace|change|dummy|fake|synthetic|test|mock|insert|redacted)")
counts=Counter();seen=set();skips=Counter();scanned=0
listing=subprocess.check_output(["git","rev-list","--objects","HEAD"],text=True)
for line in listing.splitlines():
    parts=line.split(" ",1)
    if len(parts)<2:continue
    sha,path=parts
    if sha in seen:continue
    seen.add(sha)
    # No paths in output. Bound scope to likely text source, config and docs.
    if not (path.endswith((".py",".js",".ts",".tsx",".json",".yaml",".yml",".md",".txt",".toml",".ini",".sh",".ps1",".env",".example")) or path.split("/")[-1].startswith(".env")):
        skips["nonselected_path"]+=1;continue
    typ=subprocess.check_output(["git","cat-file","-t",sha],text=True).strip()
    if typ!="blob":continue
    size=int(subprocess.check_output(["git","cat-file","-s",sha],text=True))
    if size>1000000:skips["oversized"]+=1;continue
    blob=subprocess.check_output(["git","cat-file","blob",sha])
    if b"\x00" in blob:skips["binary"]+=1;continue
    scanned+=1
    for name,pat in patterns.items():
        for match in pat.finditer(blob):
            if name=="literal_sensitive_assignment" and placeholder.search(match.group(1)):continue
            counts[name]+=1
print("AUDIT_REDACTED_HISTORY",json.dumps(dict(scanned_blobs=scanned,candidate_matches=dict(counts),skips=dict(skips),heuristic_only=True),sort_keys=True))
