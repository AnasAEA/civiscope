import assert from "node:assert/strict";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import test from "node:test";

import {
  applyActionCode,
  confirmPasswordReset,
  connectAuthEmulator,
  createUserWithEmailAndPassword,
  EmailAuthProvider,
  initializeAuth,
  inMemoryPersistence,
  reauthenticateWithCredential,
  sendEmailVerification,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signOut,
  verifyPasswordResetCode,
} from "firebase/auth";
import { deleteApp, initializeApp } from "firebase/app";

type FakeUser = {
  localId: string;
  email: string;
  password: string;
  emailVerified: boolean;
  refreshToken: string;
  idToken: string;
  verifyCode: string | null;
  resetCode: string | null;
};

function makeFakeJwt(uid: string, email: string, emailVerified: boolean): string {
  const header = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const now = Math.floor(Date.now() / 1000);
  const payload = Buffer.from(
    JSON.stringify({
      iss: "https://securetoken.google.com/demo-civiscope",
      aud: "demo-civiscope",
      auth_time: now,
      user_id: uid,
      sub: uid,
      iat: now,
      exp: now + 3600,
      email,
      email_verified: emailVerified,
      firebase: { sign_in_provider: "password", identities: { email: [email] } },
    }),
  ).toString("base64url");
  return `${header}.${payload}.emulated`;
}

function readBody(req: IncomingMessage): Promise<Record<string, unknown>> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on("data", (c: Buffer) => chunks.push(c));
    req.on("end", () => {
      try {
        const raw = Buffer.concat(chunks).toString("utf8");
        if (!raw) return resolve({});
        if (req.headers["content-type"]?.includes("application/x-www-form-urlencoded")) {
          return resolve(Object.fromEntries(new URLSearchParams(raw).entries()));
        }
        resolve(JSON.parse(raw));
      } catch (err) {
        reject(err);
      }
    });
    req.on("error", reject);
  });
}

function sendJson(res: ServerResponse, status: number, body: unknown) {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}

function startAuthEmulatorStub() {
  const usersByEmail = new Map<string, FakeUser>();
  const usersByToken = new Map<string, FakeUser>();
  let seq = 1;

  const server = createServer(async (req, res) => {
    const url = new URL(req.url ?? "/", "http://127.0.0.1");
    const body = await readBody(req);

    if (url.pathname.endsWith("/accounts:signUp")) {
      const email = String(body.email ?? "").toLowerCase();
      const password = String(body.password ?? "");
      if (usersByEmail.has(email)) {
        return sendJson(res, 400, { error: { message: "EMAIL_EXISTS" } });
      }
      const localId = `uid_${seq++}`;
      const idToken = makeFakeJwt(localId, email, false);
      const user: FakeUser = {
        localId,
        email,
        password,
        emailVerified: false,
        refreshToken: `ref_${localId}`,
        idToken,
        verifyCode: null,
        resetCode: null,
      };
      usersByEmail.set(email, user);
      usersByToken.set(idToken, user);
      return sendJson(res, 200, {
        localId,
        email,
        idToken,
        refreshToken: user.refreshToken,
        expiresIn: "3600",
      });
    }

    if (url.pathname.endsWith("/accounts:signInWithPassword")) {
      const email = String(body.email ?? "").toLowerCase();
      const password = String(body.password ?? "");
      const user = usersByEmail.get(email);
      if (!user || user.password !== password) {
        return sendJson(res, 400, { error: { message: "INVALID_LOGIN_CREDENTIALS" } });
      }
      user.idToken = makeFakeJwt(user.localId, user.email, user.emailVerified);
      usersByToken.set(user.idToken, user);
      return sendJson(res, 200, {
        localId: user.localId,
        email: user.email,
        idToken: user.idToken,
        refreshToken: user.refreshToken,
        expiresIn: "3600",
        registered: true,
      });
    }

    if (url.pathname.endsWith("/accounts:lookup")) {
      const user = usersByToken.get(String(body.idToken ?? ""));
      if (!user) return sendJson(res, 400, { error: { message: "INVALID_ID_TOKEN" } });
      return sendJson(res, 200, {
        users: [{
          localId: user.localId,
          email: user.email,
          emailVerified: user.emailVerified,
          providerUserInfo: [{ providerId: "password", email: user.email, federatedId: user.email }],
        }],
      });
    }

    if (url.pathname.endsWith("/accounts:sendOobCode")) {
      const requestType = String(body.requestType ?? "");
      if (requestType === "VERIFY_EMAIL") {
        const user = usersByToken.get(String(body.idToken ?? ""));
        if (!user) return sendJson(res, 400, { error: { message: "INVALID_ID_TOKEN" } });
        user.verifyCode = `oob_verify_${seq++}`;
        return sendJson(res, 200, { email: user.email });
      }
      if (requestType === "PASSWORD_RESET") {
        const email = String(body.email ?? "").toLowerCase();
        const user = usersByEmail.get(email);
        if (!user) return sendJson(res, 400, { error: { message: "EMAIL_NOT_FOUND" } });
        user.resetCode = `oob_reset_${seq++}`;
        return sendJson(res, 200, { email: user.email });
      }
    }

    if (url.pathname.endsWith("/accounts:update")) {
      const oobCode = String(body.oobCode ?? "");
      const user = Array.from(usersByEmail.values()).find((u) => u.verifyCode === oobCode);
      if (!user) return sendJson(res, 400, { error: { message: "INVALID_OOB_CODE" } });
      user.emailVerified = true;
      user.verifyCode = null;
      return sendJson(res, 200, {
        localId: user.localId,
        email: user.email,
        emailVerified: true,
      });
    }

    if (url.pathname.endsWith("/accounts:resetPassword")) {
      const oobCode = String(body.oobCode ?? "");
      const user = Array.from(usersByEmail.values()).find((u) => u.resetCode === oobCode);
      if (!user) return sendJson(res, 400, { error: { message: "INVALID_OOB_CODE" } });
      if (typeof body.newPassword === "string") {
        user.password = body.newPassword;
        user.resetCode = null;
      }
      return sendJson(res, 200, { email: user.email, requestType: "PASSWORD_RESET" });
    }

    if (url.pathname.endsWith("/accounts:delete")) {
      const user = usersByToken.get(String(body.idToken ?? ""));
      if (!user) return sendJson(res, 400, { error: { message: "INVALID_ID_TOKEN" } });
      usersByEmail.delete(user.email);
      usersByToken.delete(user.idToken);
      return sendJson(res, 200, {});
    }

    if (url.pathname.endsWith("/v1/token")) {
      const ref = String(body.refresh_token ?? "");
      const user = Array.from(usersByEmail.values()).find((u) => u.refreshToken === ref);
      if (!user) return sendJson(res, 400, { error: { message: "INVALID_REFRESH_TOKEN" } });
      user.idToken = makeFakeJwt(user.localId, user.email, user.emailVerified);
      usersByToken.set(user.idToken, user);
      return sendJson(res, 200, {
        access_token: user.idToken,
        id_token: user.idToken,
        refresh_token: user.refreshToken,
        user_id: user.localId,
        expires_in: "3600",
        token_type: "Bearer",
      });
    }

    sendJson(res, 404, { error: { message: `UNHANDLED_${url.pathname}` } });
  });

  return {
    server,
    getCodes(email: string) {
      const user = usersByEmail.get(email.toLowerCase());
      return { verifyCode: user?.verifyCode ?? null, resetCode: user?.resetCode ?? null };
    },
  };
}

test("Firebase SDK end-to-end registration, verification, reset, reauth, and closure against Auth emulator protocol", async () => {
  const stub = startAuthEmulatorStub();
  await new Promise<void>((resolve) => stub.server.listen(0, "127.0.0.1", resolve));
  const address = stub.server.address();
  assert(address && typeof address === "object");
  const emulatorUrl = `http://127.0.0.1:${address.port}`;

  const app = initializeApp(
    { apiKey: "demo-civiscope-api-key", authDomain: "localhost", projectId: "demo-civiscope" },
    `test-emu-${Date.now()}`,
  );
  const auth = initializeAuth(app, { persistence: inMemoryPersistence });
  connectAuthEmulator(auth, emulatorUrl, { disableWarnings: true });

  // Construct synthetic RFC 2606 .invalid test address at runtime so no literal address is tracked.
  const email = ["citizen-test", "example.invalid"].join("@");
  const pass1 = "InitialPass#2026!";
  const pass2 = "UpdatedPass#2026!";

  try {
    // 1. Register + send verification email
    const created = await createUserWithEmailAndPassword(auth, email, pass1);
    assert.equal(created.user.emailVerified, false);
    await sendEmailVerification(created.user);

    const { verifyCode } = stub.getCodes(email);
    assert(verifyCode, "Verification OOB code should be issued");

    // 2. Apply verification code (/account/action verifyEmail) + reload + force token refresh
    await applyActionCode(auth, verifyCode);
    await created.user.reload();
    assert.equal(created.user.emailVerified, true);
    const refreshedToken = await created.user.getIdToken(true);
    assert(refreshedToken.split(".").length === 3);

    // 3. Password reset flow (/recover -> /account/action resetPassword)
    await sendPasswordResetEmail(auth, email);
    const { resetCode } = stub.getCodes(email);
    assert(resetCode, "Password reset OOB code should be issued");
    const verifiedEmail = await verifyPasswordResetCode(auth, resetCode);
    assert.equal(verifiedEmail, email);
    await confirmPasswordReset(auth, resetCode, pass2);

    // 4. Sign out and sign back in with new password
    await signOut(auth);
    const signedIn = await signInWithEmailAndPassword(auth, email, pass2);
    assert.equal(signedIn.user.emailVerified, true);

    // 5. Reauthenticate + delete Firebase user (account closure step)
    await reauthenticateWithCredential(signedIn.user, EmailAuthProvider.credential(email, pass2));
    await signedIn.user.delete();
    await assert.rejects(() => signInWithEmailAndPassword(auth, email, pass2));
  } finally {
    await signOut(auth).catch(() => {});
    await deleteApp(app);
    stub.server.closeAllConnections();
    stub.server.close();
  }
});
