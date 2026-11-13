/* 前端公開設定。Supabase 的 URL 與 anon（公開）金鑰可以放前端；
   絕對不要放 service key 或任何 LLM 金鑰。部署時依環境替換這兩個值。 */
window.APP_CONFIG = {
  SUPABASE_URL: "",       // 例如 https://xxxx.supabase.co
  SUPABASE_ANON_KEY: ""   // anon public key
};
