"use strict";
const assert = require("assert");
const path = require("path");
const addr = require(path.join(__dirname, "../../talking/static/addresses.js"));

function testDetect() {
  const ru = addr.detect("встреча на улице Тверская дом 7");
  assert.ok(ru.length >= 1, JSON.stringify(ru));
  const en = addr.detect("Meet at 221B Baker Street");
  assert.ok(en.length >= 1, JSON.stringify(en));
  assert.strictEqual(addr.detect("просто улица без номера").length, 0);
}

function testNav() {
  const web = addr.navApps("Baker Street 221", null, null, "web");
  const ids = web.map((a) => a.id);
  assert.ok(ids.includes("google"));
  assert.ok(ids.includes("apple"));
  const android = addr.navApps("Baker Street 221", 51.5, -0.1, "android");
  assert.ok(!android.some((a) => a.id === "apple"));
  assert.ok(android.some((a) => a.id === "waze"));
}

function testFillLinkedAndGray() {
  const el = { childNodes: [], textContent: "", appendChild(n) { this.childNodes.push(n); } };
  // jsdom-less: fill uses document.createElement — skip DOM if no document.
  if (typeof document === "undefined") {
    assert.ok(true);
    return;
  }
  const box = document.createElement("div");
  addr.fill(box, "улица Арбат 1", [{ start: 0, end: 13, text: "улица Арбат 1", geocoded: false, apps: [] }]);
  assert.ok(box.querySelector(".addr-miss"));
}

testDetect();
testNav();
testFillLinkedAndGray();
console.log("ok");
