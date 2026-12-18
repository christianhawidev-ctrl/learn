<!-- Vue 3 (Nuxt, Vite). Usage:
  <FaceIdButton api-url="https://faceid.myorg.ac.ke" public-key="pk_..." @token="t => fetch('/auth/faceid/token', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({token: t})})" />
  For single sign-on just link to your backend:  <a href="/auth/faceid/redirect">Sign in with AuraScan</a> -->
<script setup>
import { onMounted, ref } from "vue";
const props = defineProps({ apiUrl: { type: String, required: true }, publicKey: { type: String, required: true }, appName: String, label: { type: String, default: "Sign in with face" } });
const emit = defineEmits(["token", "error"]);
const fa = ref(null);
onMounted(() => {
  const make = () => (fa.value = new window.FaceAuth({ apiUrl: props.apiUrl, apiKey: props.publicKey, appName: props.appName }));
  if (window.FaceAuth) return make();
  const s = document.createElement("script");
  s.src = props.apiUrl.replace(/\/+$/, "") + "/static/faceauth.js";
  s.onload = make; document.head.appendChild(s);
});
async function signIn() {
  try { const r = await fa.value.login(); if (r.verified) emit("token", r.token, r); }
  catch (e) { if (e.code !== "cancelled") emit("error", e); }
}
</script>
<template>
  <button type="button" :disabled="!fa" @click="signIn"
    style="display:inline-flex;align-items:center;gap:8px;padding:11px 18px;border-radius:10px;background:#4f46e5;color:#fff;font-weight:600;border:0;cursor:pointer">
    <span aria-hidden="true">🙂</span> {{ label }}
  </button>
</template>
