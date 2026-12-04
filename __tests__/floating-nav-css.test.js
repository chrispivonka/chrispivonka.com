/**
 * The minimised-nav bubble sets `display: flex`, which beats the browser's
 * default `[hidden] { display: none }`. Without an explicit [hidden] rule the
 * bubble stays on screen while the nav window is open and clicking it does nothing.
 */
import { readFileSync } from "fs";

describe("floating nav bubble CSS", () => {
  const css = readFileSync(new URL("../css/styles.css", import.meta.url), "utf8");

  test("hidden bubble is not displayed", () => {
    expect(css).toMatch(/\.floating-nav-bubble\[hidden\]\s*\{\s*display:\s*none/);
  });
});
