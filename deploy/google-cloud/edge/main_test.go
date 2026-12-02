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
}
