package main

import (
	"crypto/subtle"
	"errors"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"strings"
	"time"
)

const (
	defaultPublicOrigin   = "https://civiscope.cloud.run"
	defaultUpstreamOrigin = "https://civiscope-citizen-web-667190067067.europe-west9.run.app"
	edgeAuthHeader        = "X-Civiscope-Edge-Auth"
)

type config struct {
	publicOrigin   *url.URL
	upstreamOrigin *url.URL
	edgeAuthToken  string
}

func loadConfig(getenv func(string) string) (*config, error) {
	pubRaw := strings.TrimSpace(getenv("EDGE_PUBLIC_ORIGIN"))
	if pubRaw == "" {
		pubRaw = defaultPublicOrigin
	}
	upRaw := strings.TrimSpace(getenv("EDGE_UPSTREAM_ORIGIN"))
	if upRaw == "" {
		upRaw = defaultUpstreamOrigin
	}

	pub, err := parseStrictHTTPSOrigin(pubRaw)
	if err != nil {
		return nil, errors.New("invalid EDGE_PUBLIC_ORIGIN: " + err.Error())
	}
	up, err := parseStrictHTTPSOrigin(upRaw)
	if err != nil {
		return nil, errors.New("invalid EDGE_UPSTREAM_ORIGIN: " + err.Error())
	}
	if strings.EqualFold(pub.Host, up.Host) {
		return nil, errors.New("EDGE_UPSTREAM_ORIGIN must differ from EDGE_PUBLIC_ORIGIN")
	}

	return &config{
		publicOrigin:   pub,
		upstreamOrigin: up,
		edgeAuthToken:  strings.TrimSpace(getenv("EDGE_AUTH_TOKEN")),
	}, nil
}

func parseStrictHTTPSOrigin(raw string) (*url.URL, error) {
	u, err := url.Parse(raw)
	if err != nil {
		return nil, err
	}
	if u.Scheme != "https" || u.Host == "" || u.User != nil || u.Path != "" && u.Path != "/" || u.RawQuery != "" || u.Fragment != "" {
		return nil, errors.New("must be a bare https origin")
	}
	u.Path = ""
	return u, nil
}

func isAllowedMethod(method string) bool {
	switch method {
	case http.MethodGet, http.MethodHead, http.MethodPost, http.MethodPut, http.MethodPatch, http.MethodDelete:
		return true
	default:
		return false
	}
}

func hasControlOrBackslash(s string) bool {
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c < 0x20 || c == 0x7f || c == '\\' {
			return true
		}
	}
	return false
}

func stripHopAndUntrustedHeaders(h http.Header) {
	for _, k := range []string{
		"X-Forwarded-Host",
		"X-Forwarded-Proto",
		"X-Forwarded-Port",
		"X-Forwarded-Server",
		"Forwarded",
		"X-Original-URL",
		"X-Rewrite-URL",
		"X-Serverless-Authorization",
		edgeAuthHeader,
	} {
		h.Del(k)
	}
}

func newEdgeHandler(cfg *config, transport http.RoundTripper) http.Handler {
	proxy := &httputil.ReverseProxy{
		FlushInterval: -1,
		Transport:     transport,
		Rewrite: func(pr *httputil.ProxyRequest) {
			stripHopAndUntrustedHeaders(pr.Out.Header)
			pr.SetURL(cfg.upstreamOrigin)
			// Send upstream's Cloud Run host so Google Frontend routes cleanly without looping.
			pr.Out.Host = cfg.upstreamOrigin.Host
			// Normalize leading slashes so protocol-relative paths cannot be smuggled.
			cleanPath := "/" + strings.TrimLeft(pr.In.URL.EscapedPath(), "/")
			pr.Out.URL.Path = cleanPath
			pr.Out.URL.RawPath = cleanPath
			pr.Out.URL.RawQuery = pr.In.URL.RawQuery
			pr.Out.Header.Set("X-Forwarded-Host", cfg.publicOrigin.Host)
			pr.Out.Header.Set("X-Forwarded-Proto", "https")
			if cfg.edgeAuthToken != "" {
				pr.Out.Header.Set(edgeAuthHeader, cfg.edgeAuthToken)
			}
		},
		ModifyResponse: func(resp *http.Response) error {
			// Rewrite upstream self-redirects back to the canonical public origin.
			if loc := resp.Header.Get("Location"); loc != "" {
				upstreamPrefix := cfg.upstreamOrigin.Scheme + "://" + cfg.upstreamOrigin.Host
				if strings.HasPrefix(loc, upstreamPrefix) {
					rest := strings.TrimPrefix(loc, upstreamPrefix)
					if rest == "" || strings.HasPrefix(rest, "/") || strings.HasPrefix(rest, "?") {
						resp.Header.Set("Location", cfg.publicOrigin.Scheme+"://"+cfg.publicOrigin.Host+rest)
					}
				}
			}
			return nil
		},
		ErrorHandler: func(w http.ResponseWriter, r *http.Request, err error) {
			// Log only non-sensitive error class; never log cookies, auth headers, or query strings.
			log.Printf("upstream proxy error: method=%s path=%s", r.Method, r.URL.Path)
			w.Header().Set("Cache-Control", "no-store")
			http.Error(w, "bad gateway", http.StatusBadGateway)
		},
	}

	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/healthz" && (r.Method == http.MethodGet || r.Method == http.MethodHead) {
			w.Header().Set("Cache-Control", "no-store")
			w.WriteHeader(http.StatusOK)
			return
		}

		// Reject open-proxy absolute-URI requests (e.g. GET https://evil.example/ HTTP/1.1).
		if r.URL.IsAbs() || r.RequestURI != "" && (strings.HasPrefix(r.RequestURI, "http://") || strings.HasPrefix(r.RequestURI, "https://")) {
			w.Header().Set("Cache-Control", "no-store")
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		if !isAllowedMethod(r.Method) {
			w.Header().Set("Cache-Control", "no-store")
			w.Header().Set("Allow", "GET, HEAD, POST, PUT, PATCH, DELETE")
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}

		// Enforce exact canonical public hostname (never act as a wildcard proxy).
		if subtle.ConstantTimeCompare([]byte(strings.ToLower(r.Host)), []byte(strings.ToLower(cfg.publicOrigin.Host))) != 1 {
			w.Header().Set("Cache-Control", "no-store")
			http.NotFound(w, r)
			return
		}

		if hasControlOrBackslash(r.URL.EscapedPath()) || hasControlOrBackslash(r.URL.RawQuery) {
			w.Header().Set("Cache-Control", "no-store")
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		proxy.ServeHTTP(w, r)
	})
}

func main() {
	cfg, err := loadConfig(os.Getenv)
	if err != nil {
		log.Fatal(err)
	}
	transport := &http.Transport{
		ForceAttemptHTTP2:     true,
		MaxIdleConns:          100,
		MaxIdleConnsPerHost:   50,
		IdleConnTimeout:       60 * time.Second,
		TLSHandshakeTimeout:   5 * time.Second,
		ResponseHeaderTimeout: 35 * time.Second,
		ExpectContinueTimeout: 1 * time.Second,
	}
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}
	srv := &http.Server{
		Addr:              ":" + port,
		Handler:           newEdgeHandler(cfg, transport),
		ReadHeaderTimeout: 10 * time.Second,
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      60 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
	log.Printf("edge router listening on :%s -> %s", port, cfg.upstreamOrigin.Host)
	if err := srv.ListenAndServe(); err != nil {
		log.Fatal(err)
	}
}
