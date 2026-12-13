#!/bin/bash
# Terraform Deployment Script for CrossPilot
# Usage: ./deploy-terraform.sh <environment> <command>
#   environment: dev | prod
#   command: init | plan | apply | destroy

set -euo pipefail

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Check arguments
if [ $# -lt 2 ]; then
    echo -e "${RED}Usage: $0 <environment> <command>${NC}"
    echo "  environment: dev | prod"
    echo "  command: init | plan | apply | destroy"
    exit 1
fi

ENVIRONMENT=$1
COMMAND=$2

# Validate environment
if [ "$ENVIRONMENT" != "dev" ] && [ "$ENVIRONMENT" != "prod" ]; then
    echo -e "${RED}Error: environment must be 'dev' or 'prod'${NC}"
    exit 1
fi

# Project IDs
case $ENVIRONMENT in
    dev)
        PROJECT_ID="crosspilot-dev"
        ;;
    prod)
        PROJECT_ID="crosspilot-prod"
        ;;
esac

# Change to environment directory
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/environments/$ENVIRONMENT"

# Check for terraform.tfvars
if [ ! -f "terraform.tfvars" ]; then
    echo -e "${YELLOW}Warning: terraform.tfvars not found${NC}"
    echo -e "${YELLOW}Creating from example...${NC}"
    cp terraform.tfvars.example terraform.tfvars
    echo -e "${RED}Please edit terraform.tfvars with your organization_id and billing_account${NC}"
    exit 1
fi

ACTIVE_ACCOUNT="$(gcloud auth list --filter=status:ACTIVE --format='value(account)' | head -1 || true)"
ACTIVE_PROJECT="$(gcloud config get-value project 2>/dev/null || true)"

echo -e "${YELLOW}Active gcloud account:${NC} ${ACTIVE_ACCOUNT:-<none>}"
echo -e "${YELLOW}Active gcloud project:${NC} ${ACTIVE_PROJECT:-<none>}"
echo -e "${YELLOW}Expected project for ${ENVIRONMENT}:${NC} $PROJECT_ID"

if [[ "$ENVIRONMENT" == "prod" ]]; then
    echo -e "${RED}WARNING: You are operating on the PROD environment.${NC}"
fi

terraform init -input=false

show_plan() {
    terraform show tfplan
}

# Run Terraform command
case $COMMAND in
    init)
        echo -e "${GREEN}Initializing Terraform for $ENVIRONMENT environment...${NC}"
        terraform init -input=false
        ;;
    plan)
        echo -e "${GREEN}Planning Terraform for $ENVIRONMENT environment...${NC}"
        terraform plan -lock-timeout=5m -var-file="terraform.tfvars" -out=tfplan
        show_plan
        ;;
    apply)
        echo -e "${GREEN}Applying Terraform for $ENVIRONMENT environment...${NC}"
        echo -e "${YELLOW}This will create/modify resources in GCP project: $PROJECT_ID${NC}"
        terraform plan -lock-timeout=5m -var-file="terraform.tfvars" -out=tfplan
        show_plan
        read -r -p "Type the expected project id to continue: " CONFIRM_PROJECT
        if [[ "$CONFIRM_PROJECT" == "$PROJECT_ID" ]]; then
            if [[ "$ENVIRONMENT" == "prod" ]]; then
                read -r -p "Type PROD to confirm production apply: " PROD_CONFIRM
                if [[ "$PROD_CONFIRM" != "PROD" ]]; then
                    echo "Aborted."
                    exit 1
                fi
            fi
            terraform apply tfplan
        else
            echo "Aborted."
            exit 1
        fi
        ;;
    destroy)
        echo -e "${RED}Destroying Terraform for $ENVIRONMENT environment...${NC}"
        echo -e "${RED}This will DELETE ALL RESOURCES in GCP project: $PROJECT_ID${NC}"
        terraform plan -destroy -lock-timeout=5m -var-file="terraform.tfvars" -out=tfplan
        show_plan
        read -r -p "Type 'DESTROY $PROJECT_ID' to continue: " DESTROY_CONFIRM
        if [[ "$DESTROY_CONFIRM" == "DESTROY $PROJECT_ID" ]]; then
            if [[ "$ENVIRONMENT" == "prod" ]]; then
                read -r -p "Type PROD-DESTROY to confirm production destroy: " PROD_DESTROY_CONFIRM
                if [[ "$PROD_DESTROY_CONFIRM" != "PROD-DESTROY" ]]; then
                    echo "Aborted."
                    exit 1
                fi
            fi
            terraform apply tfplan
        else
            echo "Aborted."
            exit 1
        fi
        ;;
    *)
        echo -e "${RED}Error: unknown command '$COMMAND'${NC}"
        echo "Valid commands: init, plan, apply, destroy"
        exit 1
        ;;
esac

echo -e "${GREEN}Done!${NC}"
