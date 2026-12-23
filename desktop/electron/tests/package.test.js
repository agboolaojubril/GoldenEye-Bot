const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const electronDir = path.resolve(__dirname, "..");

test("Electron shell contains no trading engine implementation", () => {
  const source = fs.readFileSync(path.join(electronDir, "main.js"), "utf8");
  assert.doesNotMatch(source, /MetaTrader|RiskEngine|StrategyEngine|order_send/i);
  assert.match(source, /127\.0\.0\.1/);
  assert.match(source, /\/api\/health/);
});

test("Electron package bundles the existing backend executable", () => {
  const packageJson = JSON.parse(
    fs.readFileSync(path.join(electronDir, "package.json"), "utf8"),
  );
  const resources = packageJson.build.extraResources;
  assert.ok(resources.some((item) =>
    item.from === "../dist/GoldenEye" && item.to === "backend",
  ));
  assert.equal(packageJson.build.win.target[0], "nsis");
});
