const fs = require("node:fs");
const path = require("node:path");

const backendBundle = path.join(__dirname, "dist", "backend", "lingmou-backend");
const extraResource = fs.existsSync(backendBundle) ? [backendBundle] : [];

module.exports = {
  packagerConfig: {
    asar: true,
    executableName: "lingmou-agent-security",
    icon: path.join(__dirname, "assets", "icon"),
    extraResource,
    electronLanguages: ["zh-CN", "en-US"],
    ignore: [
      /^\/(?:build|dist|node_modules|scripts|test)(?:\/|$)/,
      /^\/(?:backend_entry\.py|forge\.config\.cjs|lingmou-backend\.spec|package-lock\.json)$/,
    ],
  },
  rebuildConfig: {},
  makers: [
    {
      name: "@electron-forge/maker-deb",
      config: {
        options: {
          name: "lingmou-agent-security",
          productName: "灵眸 Agent 安全中心",
          maintainer: "Lingmou",
          categories: ["Development", "Security"],
          icon: path.join(__dirname, "assets", "icon.png"),
        },
      },
    },
    {
      name: "@electron-forge/maker-zip",
      platforms: ["linux"],
    },
  ],
};
