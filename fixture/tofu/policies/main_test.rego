package cikit.policy_test

import rego.v1

import data.cikit.policy

test_allows_encrypted_prod if {
	count(policy.deny) == 0 with input as {"environment": "prod", "encryption_enabled": true}
}

test_denies_unencrypted_prod if {
	count(policy.deny) == 1 with input as {"environment": "prod", "encryption_enabled": false}
}
