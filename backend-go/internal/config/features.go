package config

import (
	"fmt"
	"os"
	"strings"
)

// FeatureNames matches the optional navigation switches in FeaturesConfig.
var FeatureNames = []string{"insights", "repos", "traceability", "gantt", "lean_kanban", "ai_agent", "ai_sdlc", "five_whys", "value_map", "pm_assessment", "processes", "defect_analysis", "custom_dashboard", "metrics"}

func loadFeatures() (map[string]bool, error) {
	result := make(map[string]bool, len(FeatureNames))
	for _, name := range FeatureNames {
		key := "RDTOOLS_FEATURES__" + strings.ToUpper(name)
		raw, present := os.LookupEnv(key)
		if !present {
			result[name] = false
			continue
		}
		switch strings.ToLower(raw) {
		case "1", "true", "t", "yes", "y", "on":
			result[name] = true
		case "0", "false", "f", "no", "n", "off":
			result[name] = false
		default:
			return nil, fmt.Errorf("%s must be a boolean", key)
		}
	}
	return result, nil
}
