package cikit.policy

import rego.v1

deny contains msg if {
	input.environment == "prod"
	not input.encryption_enabled
	msg := "production resources must enable encryption"
}
