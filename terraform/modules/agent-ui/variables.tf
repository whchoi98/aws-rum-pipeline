variable "project_name" {
  type = string
}
variable "vpc_id" {
  type = string
}
variable "public_subnet_ids" {
  type = list(string)
}
variable "instance_type" {
  type    = string
  default = "t4g.large"
}
variable "agentcore_endpoint_arn" {
  type = string
}
variable "edge_auth_qualified_arn" {
  description = "Lambda@Edge viewer-request 버전 ARN (인증)"
  type        = string
  default     = ""
}
variable "origin_verify_secret_name" {
  description = "CloudFront → ALB 오리진 검증 헤더(X-Origin-Verify) 값을 담은 Secrets Manager 시크릿 이름. 값 자체는 코드/tfvars에 두지 않는다."
  type        = string
  default     = "rum-pipeline/dev/cloudfront-origin-verify"
}
variable "tags" {
  type    = map(string)
  default = {}
}
