"""Browser sign-in for password-protected studio deployments."""
import hashlib
import hmac
import time

from fastapi.responses import HTMLResponse

COOKIE = "twnn_access"
LIFETIME = 30 * 24 * 60 * 60


def signature(password: str, session: str, expires: int) -> str:
    return hmac.new(password.encode(), f"twnn-access:{session}:{expires}".encode(), hashlib.sha256).hexdigest()


def issue_access(password: str, session: str) -> str:
    expires = int(time.time()) + LIFETIME
    return f"{expires}.{signature(password, session, expires)}"


def has_access(password: str, session: str, cookie: str) -> bool:
    expires, _, proof = cookie.partition(".")
    if len(expires) != 10 or not expires.isascii() or not expires.isdecimal() or len(proof) != 64:
        return False
    expiry = int(expires)
    return expiry > time.time() and hmac.compare_digest(proof.encode(), signature(password, session, expiry).encode())


def sign_in_page(incorrect: bool = False) -> HTMLResponse:
    error = '<p class="error" role="alert">That password didn’t match. Try pasting it again.</p>' if incorrect else ''
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#101015"><title>Sign in | TWNN Studio</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;padding:24px;
background:#101015;color:#f6f4fb;font:16px system-ui,sans-serif;color-scheme:dark}}
main{{width:min(100%,400px);background:#1a1823;border:1px solid #393142;border-radius:18px;padding:26px}}
h1{{margin:0;font-size:29px;letter-spacing:-.04em}}p{{color:#c0b4cb;line-height:1.5}}
label{{display:block;margin:24px 0 8px;font-weight:650}}
input,button{{width:100%;min-height:48px;border-radius:9px;font:inherit}}
input{{background:#111017;color:#fff;border:1px solid #534560;padding:10px 12px}}
button{{margin-top:16px;background:#ff568f;color:#210d18;border:0;font-weight:750;cursor:pointer}}
.error{{color:#ffacca;margin-bottom:0}}
</style></head><body><main>
<h1>TWNN Studio</h1><p>Enter your studio password to open the recording workspace.</p>
<form method="post" action="/sign-in">
<label for="password">Studio password</label>
<input id="password" name="password" type="password" autocomplete="current-password" autocapitalize="none" spellcheck="false" maxlength="200" required>
{error}<button type="submit">Open studio</button>
</form></main></body></html>""", status_code=401 if incorrect else 200,
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})
