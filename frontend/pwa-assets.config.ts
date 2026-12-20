import { defineConfig, minimal2023Preset } from "@vite-pwa/assets-generator/config";

export default defineConfig({
  headLinkOptions: { preset: "2023" },
  preset: {
    ...minimal2023Preset,
    // The tile colour, so the mark has no seam; 0.34 keeps the card's corners inside Android's 80 % circle.
    maskable: { ...minimal2023Preset.maskable, padding: 0.34, resizeOptions: { background: "#1b222c" } },
    apple: { ...minimal2023Preset.apple, padding: 0.12, resizeOptions: { background: "#1b222c" } },
  },
  images: ["public/favicon.svg"],
});
