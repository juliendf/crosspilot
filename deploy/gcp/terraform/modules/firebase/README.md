# Firebase Module

This module configures Firebase for CrossPilot.

## Resources Created

- Firebase project
- Firebase Authentication
- Firestore database
- Firebase Hosting

## Usage

```hcl
module "firebase" {
  source = "../modules/firebase"

  project_id    = "crosspilot-prod"
  location      = "europe-west"
}
```