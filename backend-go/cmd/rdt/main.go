// Command rdt is the RDTools developer CLI for querying work items,
// shared contexts, AI4Coding governance metrics, and creating branch names.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
)

func main() {
	if len(os.Args) < 2 {
		printUsage()
		os.Exit(1)
	}
	baseURL := strings.TrimRight(os.Getenv("RDTOOLS_URL"), "/")
	if baseURL == "" {
		baseURL = "http://localhost:8000"
	}
	token := os.Getenv("RDTOOLS_TOKEN")
	switch os.Args[1] {
	case "branch":
		if len(os.Args) < 3 {
			fmt.Fprintln(os.Stderr, "usage: rdt branch <WORK_ITEM_KEY> [slug]")
			os.Exit(2)
		}
		slug := "work"
		if len(os.Args) >= 4 {
			slug = strings.ToLower(strings.ReplaceAll(strings.Join(os.Args[3:], "-"), " ", "-"))
		}
		fmt.Printf("feat/%s-%s\n", strings.ToLower(os.Args[2]), slug)
	case "items":
		mustGet(baseURL+"/api/v1/work-items/?limit=20", token)
	case "contexts":
		if len(os.Args) < 3 {
			fmt.Fprintln(os.Stderr, "usage: rdt contexts <PROJECT_ID>")
			os.Exit(2)
		}
		mustGet(baseURL+"/api/v1/ai-governance/shared-contexts?project_id="+os.Args[2], token)
	case "governance":
		if len(os.Args) < 3 {
			fmt.Fprintln(os.Stderr, "usage: rdt governance <PROJECT_ID>")
			os.Exit(2)
		}
		mustGet(baseURL+"/api/v1/ai-governance/projects/"+os.Args[2]+"/metrics?days=30", token)
	default:
		printUsage()
		os.Exit(1)
	}
}

func printUsage() {
	fmt.Println("rdt - RDTools Developer CLI")
	fmt.Println("Commands:")
	fmt.Println("  rdt items                     List recent work items")
	fmt.Println("  rdt contexts <PROJECT_ID>     Fetch shared contexts (五同原则)")
	fmt.Println("  rdt governance <PROJECT_ID>   Show AI4Coding 4-metric baseline")
	fmt.Println("  rdt branch <KEY> [slug]       Generate standardized branch name")
}

func mustGet(targetURL, token string) {
	client, err := outboundhttp.Client(context.Background(), targetURL)
	if err != nil {
		fmt.Fprintln(os.Stderr, "http client error:", err)
		os.Exit(1)
	}
	req, err := http.NewRequestWithContext(context.Background(), http.MethodGet, targetURL, nil)
	if err != nil {
		fmt.Fprintln(os.Stderr, "request error:", err)
		os.Exit(1)
	}
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	resp, err := client.Do(req)
	if err != nil {
		fmt.Fprintln(os.Stderr, "request failed:", err)
		os.Exit(1)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	var pretty any
	if json.Unmarshal(body, &pretty) == nil {
		out, _ := json.MarshalIndent(pretty, "", "  ")
		fmt.Println(string(out))
		return
	}
	fmt.Println(string(body))
}
