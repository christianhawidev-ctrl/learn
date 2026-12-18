// React (Next.js, Vite, CRA). Two ways to sign in with AuraScan:
//   <FaceIdSsoButton href="/auth/faceid/redirect" />                 → recommended: your backend handles OIDC
//   <FaceIdButton apiUrl="https://faceid.myorg.ac.ke" publicKey="pk_..." onToken={sendToBackend} />  → popup on the page
import { useCallback, useEffect, useRef, useState } from "react";

const style = { display: "inline-flex", alignItems: "center", gap: 8, padding: "11px 18px", borderRadius: 10, background: "#4f46e5",
  color: "#fff", fontWeight: 600, border: 0, cursor: "pointer", textDecoration: "none", fontFamily: "inherit" };

export function FaceIdSsoButton({ href = "/auth/faceid/redirect", children = "Sign in with AuraScan", ...rest }) {
  return <a href={href} style={style} {...rest}><span aria-hidden>🙂</span> {children}</a>;
}

/** Loads faceauth.js from your AuraScan server once. */
export function useFaceAuth(apiUrl, publicKey, appName) {
  const [fa, setFa] = useState(null);
  useEffect(() => {
    const make = () => setFa(new window.FaceAuth({ apiUrl, apiKey: publicKey, appName }));
    if (window.FaceAuth) return make();
    const src = `${apiUrl.replace(/\/+$/, "")}/static/faceauth.js`;
    let s = document.querySelector(`script[src="${src}"]`);
    if (!s) { s = document.createElement("script"); s.src = src; s.async = true; document.head.appendChild(s); }
    s.addEventListener("load", make);
    return () => s.removeEventListener("load", make);
  }, [apiUrl, publicKey, appName]);
  return fa;
}

/** Face-scan popup. onToken(token) must POST the token to YOUR backend, which verifies it with the secret key. */
export function FaceIdButton({ apiUrl, publicKey, appName, onToken, onError, children = "Sign in with face" }) {
  const fa = useFaceAuth(apiUrl, publicKey, appName);
  const busy = useRef(false);
  const click = useCallback(async () => {
    if (!fa || busy.current) return;
    busy.current = true;
    try { const r = await fa.login(); if (r.verified) await onToken(r.token, r); }
    catch (e) { if (e.code !== "cancelled") (onError || alert)(e.message || e); }
    finally { busy.current = false; }
  }, [fa, onToken, onError]);
  return <button type="button" onClick={click} disabled={!fa} style={style}><span aria-hidden>🙂</span> {children}</button>;
}

/** "Enable face sign-in" for a signed-in user. onScan(challengeId) must POST to YOUR backend's link endpoint. */
export function FaceIdEnableButton({ apiUrl, publicKey, appName, onScan, children = "Enable face sign-in" }) {
  const fa = useFaceAuth(apiUrl, publicKey, appName);
  return <button type="button" disabled={!fa} style={style} onClick={async () => {
    try { const s = await fa.scan({ title: "Set up face sign-in" }); await onScan(s.challenge_id); }
    catch (e) { if (e.code !== "cancelled") alert(e.message); }
  }}><span aria-hidden>🙂</span> {children}</button>;
}
