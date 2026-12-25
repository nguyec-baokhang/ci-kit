run "default_prefix" {
  command = plan

  assert {
    condition     = output.name_prefix == "cikit-dev"
    error_message = "Expected default name_prefix to be cikit-dev."
  }
}

run "prod_prefix" {
  command = plan

  variables {
    environment = "prod"
  }

  assert {
    condition     = output.name_prefix == "cikit-prod"
    error_message = "Expected prod name_prefix to be cikit-prod."
  }
}
