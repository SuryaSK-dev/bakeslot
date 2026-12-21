import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({mode}) => ({
  plugins: [react()],
  // Drop even the public endpoint and user-pool settings in the guest artifact.
  define: mode === "guest" ? Object.fromEntries(
    ["VITE_COGNITO_CLIENT","VITE_COGNITO_REGION","VITE_API_URL","VITE_BEDROCK"]
      .map(key => ["import.meta.env." + key, JSON.stringify("")])
  ) : {},
}));
