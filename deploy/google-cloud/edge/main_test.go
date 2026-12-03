package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
)

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func testConfig(t *testing.T, edgeToken string) *config {
	t.Helper()
	pub, err := url.Parse("https://civiscope.cloud.run")
	if err != nil {
		t.Fatal(err)
	}
	up, err := url.Parse("https://civiscope-citizen-web-667190067067.europe-west9.run.app")
	if err != nil {
		t.Fatal(err)
	}
	return &config{publicOrigin: pub, upstreamOrigin: up, edgeAuthToken: edgeToken}
}

func TestRejectsWrongHost(t *testing.T) {
	called := false
	h := newEdgeHandler(testConfig(t, "secret"), roundTripFunc(func(r *http.Request) (*http.Response, error) {
		called = true
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("ok")), Header: make(http.Header)}, nil
	}))
	req := httptest.NewRequest(http.MethodGet, "/cases", nil)
	req.Host = "evil.example"
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusNotFound || called {
		t.Fatalf("expected 404 without upstream call, got code=%d called=%v", rec.Code, called)
	}
}

func TestRejectsOpenProxyAbsoluteURIAndDisallowedMethod(t *testing.T) {
	called := false
	h := newEdgeHandler(testConfig(t, "secret"), roundTripFunc(func(r *http.Request) (*http.Response, error) {
		called = true
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("ok")), Header: make(http.Header)}, nil
	}))

	req := httptest.NewRequest(http.MethodGet, "https://attacker.example/steal", nil)
	req.Host = "civiscope.cloud.run"
	req.RequestURI = "https://attacker.example/steal"
	req.Header.Set("Authorization", "Bearer top-secret")
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusBadRequest || called {
		t.Fatalf("expected 400 on absolute URI, got code=%d called=%v", rec.Code, called)
	}

	req2 := httptest.NewRequest(http.MethodConnect, "/tunnel", nil)
	req2.Host = "civiscope.cloud.run"
	rec2 := httptest.NewRecorder()
	h.ServeHTTP(rec2, req2)
	if rec2.Code != http.StatusMethodNotAllowed || called {
		t.Fatalf("expected 405 on CONNECT, got code=%d called=%v", rec2.Code, called)
	}
}

func TestStripsSpoofedHeadersPreservesAuthCookiesOriginAndQuery(t *testing.T) {
	var seen *http.Request
	h := newEdgeHandler(testConfig(t, "edge-tok-123"), roundTripFunc(func(r *http.Request) (*http.Response, error) {
		seen = r.Clone(r.Context())
		hdr := make(http.Header)
		hdr.Add("Set-Cookie", "__Host-civiscope-live=abc; Path=/; HttpOnly; Secure; SameSite=Strict")
		hdr.Set("Location", "https://civiscope-citizen-web-667190067067.europe-west9.run.app/live-demo?job=123")
		return &http.Response{StatusCode: http.StatusFound, Body: io.NopCloser(strings.NewReader("")), Header: hdr}, nil
	}))

	req := httptest.NewRequest(http.MethodPost, "/api/investigations/session?job=123", strings.NewReader(`{}`))
	req.Host = "civiscope.cloud.run"
	req.RequestURI = "/api/investigations/session?job=123"
	req.Header.Set("Origin", "https://civiscope.cloud.run")
	req.Header.Set("Authorization", "Bearer firebase-jwt")
	req.Header.Set("Cookie", "__Host-civiscope-live=old")
	req.Header.Set("X-Forwarded-Host", "spoofed.example")
	req.Header.Set("X-Civiscope-Edge-Auth", "forged")
	req.Header.Set("X-Serverless-Authorization", "forged")

	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)

	if seen == nil {
		t.Fatal("upstream not called")
	}
	if seen.Host != "civiscope-citizen-web-667190067067.europe-west9.run.app" {
		t.Fatalf("unexpected upstream host: %s", seen.Host)
	}
	if seen.Header.Get("X-Forwarded-Host") != "civiscope.cloud.run" {
		t.Fatalf("expected canonical X-Forwarded-Host, got %q", seen.Header.Get("X-Forwarded-Host"))
	}
	if seen.Header.Get("X-Civiscope-Edge-Auth") != "edge-tok-123" {
		t.Fatalf("expected injected edge auth token, got %q", seen.Header.Get("X-Civiscope-Edge-Auth"))
	}
	if seen.Header.Get("X-Serverless-Authorization") != "" {
		t.Fatalf("expected spoofed X-Serverless-Authorization stripped")
	}
	if seen.Header.Get("Origin") != "https://civiscope.cloud.run" || seen.Header.Get("Authorization") != "Bearer firebase-jwt" || seen.Header.Get("Cookie") != "__Host-civiscope-live=old" {
		t.Fatalf("origin/auth/cookie not preserved")
	}
	if seen.URL.RawQuery != "job=123" {
		t.Fatalf("query not preserved: %q", seen.URL.RawQuery)
	}
	if got := rec.Header().Get("Location"); got != "https://civiscope.cloud.run/live-demo?job=123" {
		t.Fatalf("expected rewritten Location, got %q", got)
	}
	if !strings.Contains(rec.Header().Get("Set-Cookie"), "__Host-civiscope-live=abc") {
		t.Fatalf("Set-Cookie not preserved")
	}
}

func TestNormalizesProtocolRelativePathAndRejectsBackslash(t *testing.T) {
	var seenPath string
	h := newEdgeHandler(testConfig(t, ""), roundTripFunc(func(r *http.Request) (*http.Response, error) {
		seenPath = r.URL.Path
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("ok")), Header: make(http.Header)}, nil
	}))

	req := httptest.NewRequest(http.MethodGet, "//evil.example/phish", nil)
	req.Host = "civiscope.cloud.run"
	req.RequestURI = "//evil.example/phish"
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != 200 || seenPath != "/evil.example/phish" {
		t.Fatalf("expected normalized single-slash path, got code=%d path=%q", rec.Code, seenPath)
	}

	reqBad := httptest.NewRequest(http.MethodGet, "/cases?next=a%5Cb", nil)
	reqBad.URL.RawQuery = `next=a\b`
	reqBad.Host = "civiscope.cloud.run"
	recBad := httptest.NewRecorder()
	h.ServeHTTP(recBad, reqBad)
	if recBad.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 on backslash in query, got %d", recBad.Code)
	}
}

func TestForwardingContractAssetsMediaRangeAuthAndLegacyLinks(t *testing.T) {
	const edgeSecret = "edge-contract-secret"
	upstream := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get(edgeAuthHeader) != edgeSecret || r.Header.Get("X-Forwarded-Host") != "civiscope.cloud.run" {
			http.Error(w, "untrusted edge", http.StatusForbidden)
			return
		}
		switch r.URL.Path {
		case "/_next/static/chunks/app.js":
			w.Header().Set("Content-Type", "application/javascript; charset=utf-8")
			w.Header().Set("Cache-Control", "public, max-age=31536000, immutable")
			_, _ = w.Write([]byte("console.log('ok');"))
		case "/media/hero-earth-night-1080p.mp4":
			if r.Header.Get("Range") != "bytes=0-3" {
				http.Error(w, "missing range", http.StatusBadRequest)
				return
			}
			w.Header().Set("Content-Type", "video/mp4")
			w.Header().Set("Accept-Ranges", "bytes")
			w.Header().Set("Content-Range", "bytes 0-3/16")
			w.WriteHeader(http.StatusPartialContent)
			_, _ = w.Write([]byte("ftyp"))
		case "/login":
			w.Header().Set("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
			_, _ = w.Write([]byte("Continue with Google"))
		case "/api/investigations/session":
			if r.Method == http.MethodDelete {
				http.SetCookie(w, &http.Cookie{
					Name: "__Host-civiscope-live", Value: "", Path: "/", MaxAge: -1,
					HttpOnly: true, Secure: true, SameSite: http.SameSiteStrictMode,
				})
				w.WriteHeader(http.StatusOK)
				_, _ = w.Write([]byte(`{"signed_out":true}`))
				return
			}
			if r.Header.Get("Origin") != "https://civiscope.cloud.run" || r.Header.Get("Authorization") != "Bearer google-id-token" {
				http.Error(w, "bad auth", http.StatusUnauthorized)
				return
			}
			http.SetCookie(w, &http.Cookie{
				Name: "__Host-civiscope-live", Value: "actor.exp.sig", Path: "/",
				HttpOnly: true, Secure: true, SameSite: http.SameSiteStrictMode,
			})
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write([]byte(`{"actor":"abc"}`))
		case "/live-demo":
			if r.URL.RawQuery != "job=1527248b4a2141b894d3f9305de3f1e0" {
				http.Error(w, "lost query", http.StatusBadRequest)
				return
			}
			w.Header().Set("Location", "https://"+r.Host+"/investigations/1527248b4a2141b894d3f9305de3f1e0")
			w.WriteHeader(http.StatusFound)
		case "/external-redirect":
			w.Header().Set("Location", "https://www.gov.uk/government/organisations/environment-agency")
			w.WriteHeader(http.StatusFound)
		default:
			http.NotFound(w, r)
		}
	}))
	defer upstream.Close()

	pubURL, _ := url.Parse("https://civiscope.cloud.run")
	upURL, _ := url.Parse(upstream.URL)
	h := newEdgeHandler(&config{publicOrigin: pubURL, upstreamOrigin: upURL, edgeAuthToken: edgeSecret}, upstream.Client().Transport)

	// 1. Static asset passthrough
	rAsset := httptest.NewRequest(http.MethodGet, "/_next/static/chunks/app.js", nil)
	rAsset.Host = "civiscope.cloud.run"
	wAsset := httptest.NewRecorder()
	h.ServeHTTP(wAsset, rAsset)
	if wAsset.Code != 200 || !strings.Contains(wAsset.Header().Get("Content-Type"), "javascript") || !strings.Contains(wAsset.Header().Get("Cache-Control"), "immutable") {
		t.Fatalf("static asset failed: %d %v", wAsset.Code, wAsset.Header())
	}

	// 2. Hero video Range 206 passthrough
	rMedia := httptest.NewRequest(http.MethodGet, "/media/hero-earth-night-1080p.mp4", nil)
	rMedia.Host = "civiscope.cloud.run"
	rMedia.Header.Set("Range", "bytes=0-3")
	wMedia := httptest.NewRecorder()
	h.ServeHTTP(wMedia, rMedia)
	if wMedia.Code != http.StatusPartialContent || wMedia.Header().Get("Content-Range") != "bytes 0-3/16" || wMedia.Body.String() != "ftyp" {
		t.Fatalf("media range failed: %d %v %q", wMedia.Code, wMedia.Header(), wMedia.Body.String())
	}

	// 3. Google login COOP + unified session POST & DELETE cookie lifecycle
	rLogin := httptest.NewRequest(http.MethodGet, "/login", nil)
	rLogin.Host = "civiscope.cloud.run"
	wLogin := httptest.NewRecorder()
	h.ServeHTTP(wLogin, rLogin)
	if wLogin.Code != 200 || wLogin.Header().Get("Cross-Origin-Opener-Policy") != "same-origin-allow-popups" {
		t.Fatalf("login COOP failed: %d %v", wLogin.Code, wLogin.Header())
	}

	rSess := httptest.NewRequest(http.MethodPost, "/api/investigations/session", nil)
	rSess.Host = "civiscope.cloud.run"
	rSess.Header.Set("Origin", "https://civiscope.cloud.run")
	rSess.Header.Set("Authorization", "Bearer google-id-token")
	wSess := httptest.NewRecorder()
	h.ServeHTTP(wSess, rSess)
	if wSess.Code != 200 || !strings.Contains(wSess.Header().Get("Set-Cookie"), "__Host-civiscope-live=actor.exp.sig") {
		t.Fatalf("session POST failed: %d %v", wSess.Code, wSess.Header())
	}

	rOut := httptest.NewRequest(http.MethodDelete, "/api/investigations/session", nil)
	rOut.Host = "civiscope.cloud.run"
	rOut.Header.Set("Origin", "https://civiscope.cloud.run")
	wOut := httptest.NewRecorder()
	h.ServeHTTP(wOut, rOut)
	if wOut.Code != 200 || !strings.Contains(wOut.Header().Get("Set-Cookie"), "Max-Age=0") {
		t.Fatalf("session DELETE failed: %d %v", wOut.Code, wOut.Header())
	}

	// 4. Legacy investigation link (?job=<id>) preserved & self-redirect rewritten to canonical origin
	rLeg := httptest.NewRequest(http.MethodGet, "/live-demo?job=1527248b4a2141b894d3f9305de3f1e0", nil)
	rLeg.Host = "civiscope.cloud.run"
	wLeg := httptest.NewRecorder()
	h.ServeHTTP(wLeg, rLeg)
	if wLeg.Code != http.StatusFound || wLeg.Header().Get("Location") != "https://civiscope.cloud.run/investigations/1527248b4a2141b894d3f9305de3f1e0" {
		t.Fatalf("legacy link redirect failed: %d loc=%q", wLeg.Code, wLeg.Header().Get("Location"))
	}

	// 5. External redirects are returned to the browser untouched (never followed server-side with credentials)
	rExt := httptest.NewRequest(http.MethodGet, "/external-redirect", nil)
	rExt.Host = "civiscope.cloud.run"
	rExt.Header.Set("Authorization", "Bearer google-id-token")
	wExt := httptest.NewRecorder()
	h.ServeHTTP(wExt, rExt)
	if wExt.Code != http.StatusFound || wExt.Header().Get("Location") != "https://www.gov.uk/government/organisations/environment-agency" {
		t.Fatalf("external redirect altered: %d loc=%q", wExt.Code, wExt.Header().Get("Location"))
	}
}
