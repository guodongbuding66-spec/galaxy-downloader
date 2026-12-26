import { cloudflare } from "@cloudflare/vite-plugin";
import { serwist } from "@serwist/vite";
import vinext from "vinext";
import { defineConfig, type Plugin, type ResolvedConfig } from "vite";
import { fileURLToPath } from "node:url";

import { snapshot } from "./scripts/worker-build-policy.mjs";

// Capture the source commit at compile time; never read a later deployment's
// build-info during a failure, and do not claim a revision for a dirty build.
function previewBuildRevision(command: string): string {
  if (command !== "build") return "UNVERIFIED";
  try {
    const source = snapshot();
    return source.clean && /^[0-9a-f]{40}$/.test(source.commit) ? source.commit : "UNVERIFIED";
  } catch {
    return "UNVERIFIED";
  }
}

function normalizeTreeshakePreset(value: unknown): unknown {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return value;
  }

  const config = value as Record<string, unknown>;

  if (typeof config.preset !== "string") {
    return value;
  }

  const { preset, ...rest } = config;
  return Object.keys(rest).length > 0 ? rest : preset;
}

function normalizeVinextTreeshakePlugin(): Plugin {
  return {
    name: "app:normalize-vinext-treeshake",
    configResolved(config: ResolvedConfig) {
      const normalizeRollupOptions = (rollupOptions?: Record<string, unknown>) => {
        if (!rollupOptions) {
          return;
        }

        rollupOptions.treeshake = normalizeTreeshakePreset(rollupOptions.treeshake);
      };

      normalizeRollupOptions(config.build?.rollupOptions as Record<string, unknown> | undefined);

      for (const environment of Object.values((config as ResolvedConfig & {
        environments?: Record<string, { build?: { rollupOptions?: Record<string, unknown> } }>;
      }).environments ?? {})) {
        normalizeRollupOptions(environment.build?.rollupOptions);
      }
    },
  };
}

export default defineConfig(({ command, mode }) => {
  const enableSerwist = command === "build" && mode === "production";

  return {
    define: { __GALAXY_PREVIEW_REVISION__: JSON.stringify(previewBuildRevision(command)) },
    optimizeDeps: {
      exclude: ["lucide-react", "next-intl"],
    },
    ssr: {
      optimizeDeps: {
        exclude: ["lucide-react", "next-intl"],
      },
    },
    resolve: {
      alias: {
        // Keep the public import stable while routing the production UI through
        // the browser-local OPFS/WORKERFS facade. The facade imports the mature
        // implementation relatively for HLS compatibility fallback.
        "@/lib/final-media-export": fileURLToPath(new URL("./src/lib/final-media-export-local.ts", import.meta.url)),
        "next-intl/config": fileURLToPath(new URL("./src/i18n/request.ts", import.meta.url)),
      },
    },
    plugins: [
      vinext(),
      normalizeVinextTreeshakePlugin(),
      ...cloudflare({
        inspectorPort: false,
        viteEnvironment: { name: "rsc", childEnvironments: ["ssr"] },
      }),
      ...(enableSerwist
        ? serwist({
            swSrc: "src/sw.ts",
            swDest: "client/sw.js",
            globDirectory: "dist/client",
            globPatterns: [
              "assets/**/*.{js,css}",
              "icons/**/*.{png}",
              "og/**/*.{png}",
              "*.{html,ico,svg,txt}",
            ],
            // The name-only extractor index must remain on demand;
            // an eager service-worker precache defeats its dynamic import.
            globIgnores: ["sw.js", "workbox-*.js", "worker-*.js", "assets/*worker*.js", "assets/platform-extractor-catalog-*.js"],
            injectionPoint: "self.__SW_MANIFEST",
            rollupFormat: "iife",
          })
        : []),
    ],
  };
});
