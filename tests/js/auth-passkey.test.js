"use strict";
const assert = require("assert");
const path = require("path");
const auth = require(path.join(__dirname, "../../talking/static/auth.js"));

function testErrorsAndLabels() {
  assert.ok(auth.errorMessage("en", 409, "google_taken").toLowerCase().includes("another"));
  assert.ok(auth.errorMessage("ru", 409, "google_taken").includes("привязан"));
  assert.ok(auth.errorMessage("en", 409, "passkey_taken").toLowerCase().includes("already"));
  assert.ok(auth.errorMessage("en", 401, "cloned_credential").toLowerCase().includes("cloned"));
  assert.ok(auth.errorMessage("en", 400, "passkey_unsupported").toLowerCase().includes("passkey"));
  assert.ok(auth.errorMessage("en", 503, "google_unconfigured").toLowerCase().includes("configured"));
  assert.ok(auth.errorMessage("en", 400, "confirm_required").toLowerCase().includes("confirm"));
  assert.strictEqual(auth.providerLabel("en", "google"), "Google");
  assert.strictEqual(auth.providerLabel("ru", "passkey"), "Passkey");
  assert.strictEqual(auth.STRINGS.ru.addGoogle, "Добавить Google");
  assert.strictEqual(auth.STRINGS.en.addPasskey, "Add passkey");
}

function testB64url() {
  const raw = new Uint8Array([1, 2, 3, 250, 255]).buffer;
  const encoded = auth.bufToB64url(raw);
  assert.strictEqual(encoded.includes("+"), false);
  assert.strictEqual(encoded.includes("/"), false);
  assert.strictEqual(encoded.includes("="), false);
  const back = new Uint8Array(auth.b64urlToBuf(encoded));
  assert.deepStrictEqual(Array.from(back), [1, 2, 3, 250, 255]);
}

function testReviveAndSerialize() {
  const pk = auth.revivePublicKey({
    challenge: "AQID",
    user: { id: "BAUG", name: "u" },
    allowCredentials: [{ id: "AQID", type: "public-key" }],
  });
  assert.ok(pk.challenge instanceof ArrayBuffer);
  assert.ok(pk.user.id instanceof ArrayBuffer);
  assert.ok(pk.allowCredentials[0].id instanceof ArrayBuffer);
  const cred = {
    id: "cred-1",
    rawId: new Uint8Array([9, 8, 7]).buffer,
    type: "public-key",
    authenticatorAttachment: "platform",
    getClientExtensionResults() { return {}; },
    response: {
      clientDataJSON: new Uint8Array([1]).buffer,
      authenticatorData: new Uint8Array([2]).buffer,
      signature: new Uint8Array([3]).buffer,
      userHandle: new Uint8Array([4]).buffer,
    },
  };
  const body = auth.serializeCredential(cred);
  assert.strictEqual(body.id, "cred-1");
  assert.strictEqual(body.type, "public-key");
  assert.strictEqual(body.authenticatorAttachment, "platform");
  assert.ok(body.response.clientDataJSON);
  assert.ok(body.response.signature);
}

function jsonResponse(ok, status, obj) {
  return {
    ok,
    status,
    text: async () => JSON.stringify(obj),
  };
}

function testAuthenticatePasskeyClient() {
  const calls = [];
  const fetchFn = async (url, opts) => {
    calls.push({ url, method: opts.method, body: opts.body ? JSON.parse(opts.body) : null });
    if (url.endsWith("/authenticate/options")) {
      return jsonResponse(true, 200, {
        challenge_id: "ch-1",
        publicKey: { challenge: "AQID", allowCredentials: [] },
      });
    }
    if (url.endsWith("/authenticate")) {
      return jsonResponse(true, 200, { ok: true, csrf_token: "csrf-from-server" });
    }
    throw new Error("unexpected " + url);
  };
  const credsApi = {
    async get(opts) {
      assert.ok(opts.publicKey.challenge instanceof ArrayBuffer);
      return {
        id: "cred-1",
        rawId: new Uint8Array([9]).buffer,
        type: "public-key",
        response: {
          clientDataJSON: new Uint8Array([1]).buffer,
          authenticatorData: new Uint8Array([2]).buffer,
          signature: new Uint8Array([3]).buffer,
        },
      };
    },
    async create() { throw new Error("create should not run"); },
  };
  const client = auth.createClient(fetchFn, credsApi);
  return client.authenticatePasskey().then((res) => {
    assert.strictEqual(res.ok, true);
    assert.strictEqual(client.csrf, "csrf-from-server");
    assert.strictEqual(calls.length, 2);
    assert.strictEqual(calls[1].body.challenge_id, "ch-1");
    assert.strictEqual(calls[1].body.credential.id, "cred-1");
  });
}

function testUnsupportedPasskey() {
  const client = auth.createClient(async () => { throw new Error("fetch"); }, null);
  return client.authenticatePasskey().then((res) => {
    assert.strictEqual(res.ok, false);
    assert.strictEqual(res.data.detail, "passkey_unsupported");
  });
}

function testGoogleStartClient() {
  const fetchFn = async (url, opts) => {
    assert.ok(url.endsWith("/api/auth/google/start"));
    const body = JSON.parse(opts.body);
    assert.strictEqual(body.platform, "web");
    assert.strictEqual(body.intent, "login");
    return jsonResponse(true, 200, { authorization_url: "https://accounts.google.test/auth" });
  };
  const client = auth.createClient(fetchFn, {});
  return client.googleStart({ platform: "web", intent: "login" }).then((res) => {
    assert.strictEqual(res.ok, true);
    assert.strictEqual(res.data.authorization_url.includes("accounts.google.test"), true);
  });
}

testErrorsAndLabels();
testB64url();
testReviveAndSerialize();
Promise.all([
  testAuthenticatePasskeyClient(),
  testUnsupportedPasskey(),
  testGoogleStartClient(),
]).then(() => {
  console.log("ok");
}).catch((err) => {
  console.error(err);
  process.exit(1);
});
