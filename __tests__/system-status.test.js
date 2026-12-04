/**
 * @jest-environment node
 */
import { summarizeStatus, STATUS_CHECKS } from "../js/scripts.js";

const r = (name, up) => ({ name, up });

describe("summarizeStatus", () => {
  it("is operational only when every service is up", () => {
    expect(summarizeStatus([r("a", true), r("b", true)])).toEqual({ level: "ok", text: "● ALL SYSTEMS OPERATIONAL" });
  });
  it("names the services that are down", () => {
    expect(summarizeStatus([r("site", true), r("3dprinting", false), r("kittycam", false)]))
      .toEqual({ level: "degraded", text: "● DEGRADED — 3dprinting, kittycam down" });
  });
  it("reports a major outage when nothing answers", () => {
    expect(summarizeStatus([r("a", false), r("b", false)]).level).toBe("down");
  });
});

describe("STATUS_CHECKS", () => {
  it("covers the main site and both subdomains", () => {
    expect(STATUS_CHECKS.map(c => c.name)).toEqual(["chrispivonka.com", "3dprinting", "kittycam"]);
  });
});
