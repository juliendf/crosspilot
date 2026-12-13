#!/bin/bash
# Bootstrap script for CrossPilot Terraform
# Creates a Terraform state bucket inside the target environment project.

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

ENVIRONMENT=""
LOCATION="europe-west6"
ASSUME_YES="false"

usage() {
    cat <<EOF
Usage: ./bootstrap.sh --env <dev|prod> [--yes]

Required:
  --env <dev|prod>   Target environment. The bucket will be created inside that environment project.

Optional:
  --yes              Skip interactive confirmation

Examples:
  ./bootstrap.sh --env dev
  ./bootstrap.sh --env prod --yes
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --env)
            ENVIRONMENT="$2"
            shift 2
            ;;
        --yes)
            ASSUME_YES="true"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo -e "${RED}Unknown argument: $1${NC}"
            usage
            exit 1
            ;;
    esac
done

if [[ "$ENVIRONMENT" != "dev" && "$ENVIRONMENT" != "prod" ]]; then
    echo -e "${RED}Error: --env must be 'dev' or 'prod'.${NC}"
    usage
    exit 1
fi

if [[ "$ENVIRONMENT" == "dev" ]]; then
    TARGET_PROJECT="crosspilot-dev"
    STATE_BUCKET="crosspilot-dev-terraform-state"
else
    TARGET_PROJECT="crosspilot-prod"
    STATE_BUCKET="crosspilot-prod-terraform-state"
fi

echo -e "${GREEN}CrossPilot Terraform Bootstrap${NC}"
echo ""
echo -e "${YELLOW}Environment:${NC} ${ENVIRONMENT}"
echo -e "${YELLOW}Target project:${NC} ${TARGET_PROJECT}"
echo -e "${YELLOW}State bucket:${NC} gs://${STATE_BUCKET}"
echo -e "${YELLOW}Location:${NC} ${LOCATION}"
echo ""
echo "This creates the Terraform state bucket inside the environment project itself."
echo ""

if ! command -v gcloud &> /dev/null; then
    echo -e "${RED}Error: gcloud CLI not found. Please install it first.${NC}"
    exit 1
fi

if ! command -v gsutil &> /dev/null; then
    echo -e "${RED}Error: gsutil not found. Please install Google Cloud SDK first.${NC}"
    exit 1
fi

ACTIVE_ACCOUNT="$(gcloud auth list --filter=status:ACTIVE --format='value(account)' | head -1 || true)"
ACTIVE_PROJECT="$(gcloud config get-value project 2>/dev/null || true)"

if [[ -z "$ACTIVE_ACCOUNT" ]]; then
    echo -e "${RED}Error: Not authenticated. Please run: gcloud auth login${NC}"
    exit 1
fi

if ! gcloud projects describe "$TARGET_PROJECT" --format="value(projectId)" >/dev/null 2>&1; then
    echo -e "${RED}Error: target project '${TARGET_PROJECT}' does not exist or is not accessible.${NC}"
    exit 1
fi

echo -e "${YELLOW}Current authenticated account:${NC} ${ACTIVE_ACCOUNT}"
echo -e "${YELLOW}Current gcloud project:${NC} ${ACTIVE_PROJECT:-<none>}"
echo -e "${YELLOW}Validated target project:${NC} ${TARGET_PROJECT}"
echo ""

if [[ "$ASSUME_YES" != "true" ]]; then
    read -r -p "Type the environment project ID again to confirm bucket creation in that project: " CONFIRM_PROJECT
    if [[ "$CONFIRM_PROJECT" != "$TARGET_PROJECT" ]]; then
        echo "Aborted."
        exit 1
    fi
fi

if gsutil ls "gs://${STATE_BUCKET}" &> /dev/null; then
    echo -e "${YELLOW}Bucket gs://${STATE_BUCKET} already exists.${NC}"
else
    echo -e "${GREEN}Creating bucket gs://${STATE_BUCKET} in ${LOCATION} under project ${TARGET_PROJECT}...${NC}"
    gsutil mb -p "$TARGET_PROJECT" -l "${LOCATION}" "gs://${STATE_BUCKET}"
fi

echo -e "${GREEN}Enabling versioning on gs://${STATE_BUCKET}...${NC}"
gsutil versioning set on "gs://${STATE_BUCKET}"

echo -e "${GREEN}Enabling uniform bucket-level access on gs://${STATE_BUCKET}...${NC}"
gcloud storage buckets update "gs://${STATE_BUCKET}" --project="$TARGET_PROJECT" --uniform-bucket-level-access

echo -e "${GREEN}Enforcing public access prevention on gs://${STATE_BUCKET}...${NC}"
gcloud storage buckets update "gs://${STATE_BUCKET}" --project="$TARGET_PROJECT" --public-access-prevention

echo ""
echo -e "${GREEN}Bootstrap complete!${NC}"
echo ""
echo "State bucket: gs://${STATE_BUCKET}"
echo "Next steps:"
echo "  1. cd terraform/environments/${ENVIRONMENT}"
echo "  2. cp terraform.tfvars.example terraform.tfvars"
echo "  3. Edit terraform.tfvars"
echo "  4. terraform init -reconfigure"
echo "  5. cd ../../ && ./deploy-terraform.sh ${ENVIRONMENT} apply"
