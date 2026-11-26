package api

import (
	"fmt"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
)

func (s *Server) integrationTestConnection(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	input, ok := decodeIntegrationInput(w, r, "test")
	if !ok {
		return
	}
	if err := s.store.IntegrationPermission(r.Context(), principal(user), input.project, authz.ActionAdminister); err != nil {
		s.projectCRUDError(w, err)
		return
	}
	success, message := testIntegrationConnection(r, input.platform, input.config)
	writeJSON(w, 200, map[string]any{"success": success, "message": message})
}

// testIntegrationConnection validates provider configuration and reports the result of probing the remote service.
func testIntegrationConnection(r *http.Request, platform string, config map[string]any) (bool, string) {
	value := func(key string) string { text, _ := config[key].(string); return text }
	token := value("token")
	target, display, service := "https://api.github.com/user", "GitHub", "GitHub"
	switch platform {
	case "github", "gitlab":
		if value("repo_url") == "" {
			return false, "缺少 repo_url 配置"
		}
		if token == "" {
			return false, "缺少 token 配置"
		}
		if platform == "gitlab" {
			base := value("base_url")
			if _, set := config["base_url"]; !set {
				base = "https://gitlab.com"
			}
			target = strings.TrimRight(base, "/") + "/api/v4/user"
			display, service = "GitLab", "GitLab"
		}
	case "github_actions":
		if token == "" {
			return false, "缺少 GitHub token"
		}
		display = "GitHub Actions"
	case "jenkins":
		base := value("url")
		if base == "" {
			return false, "缺少 Jenkins URL"
		}
		target = strings.TrimRight(base, "/") + "/api/json"
		display, service = "Jenkins", "Jenkins"
	case "feishu", "dingtalk", "slack":
		target = value("webhook_url")
		if target == "" {
			return false, "缺少 webhook_url 配置"
		}
		display, service = platform, platform
	case "generic_webhook":
		return true, "Generic webhook 无需连接测试"
	default:
		return false, "不支持的集成类型: " + platform
	}
	ctx := r.Context()
	client, err := outboundhttp.Client(ctx, target)
	if err != nil {
		return false, err.Error()
	}
	defer client.CloseIdleConnections()
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, target, nil)
	if err != nil {
		return false, err.Error()
	}
	switch platform {
	case "github", "github_actions":
		request.Header.Set("Authorization", "token "+token)
		request.Header.Set("Accept", "application/vnd.github.v3+json")
	case "gitlab":
		request.Header.Set("PRIVATE-TOKEN", token)
	case "jenkins":
		request.SetBasicAuth(value("username"), token)
	}
	response, err := client.Do(request)
	if err != nil {
		return false, err.Error()
	}
	defer response.Body.Close()
	if platform == "feishu" || platform == "dingtalk" || platform == "slack" {
		if response.StatusCode < 400 {
			return true, display + " 连接成功"
		}
		return false, fmt.Sprintf("%s 连接失败: HTTP %d", service, response.StatusCode)
	}
	if response.StatusCode == 200 {
		return true, display + " 连接成功"
	}
	return false, fmt.Sprintf("%s 认证失败: HTTP %d", service, response.StatusCode)
}
