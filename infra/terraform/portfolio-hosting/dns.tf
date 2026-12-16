resource "aws_acm_certificate" "portfolio" {
  count    = var.certificate_arn == null ? 1 : 0
  provider = aws.us_east_1

  domain_name       = local.wildcard_domain
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_route53_record" "certificate_validation" {
  count = var.certificate_arn == null ? 1 : 0

  zone_id = var.route53_zone_id
  name    = one(aws_acm_certificate.portfolio[0].domain_validation_options).resource_record_name
  type    = one(aws_acm_certificate.portfolio[0].domain_validation_options).resource_record_type
  records = [one(aws_acm_certificate.portfolio[0].domain_validation_options).resource_record_value]
  ttl     = 300
}

resource "aws_acm_certificate_validation" "portfolio" {
  count    = var.certificate_arn == null ? 1 : 0
  provider = aws.us_east_1

  certificate_arn         = aws_acm_certificate.portfolio[0].arn
  validation_record_fqdns = [aws_route53_record.certificate_validation[0].fqdn]
}

resource "aws_route53_record" "wildcard" {
  for_each = var.route53_zone_id != null ? toset(["A", "AAAA"]) : toset([])

  zone_id = var.route53_zone_id
  name    = local.wildcard_domain
  type    = each.key

  alias {
    name                   = aws_cloudfront_distribution.portfolio.domain_name
    zone_id                = aws_cloudfront_distribution.portfolio.hosted_zone_id
    evaluate_target_health = false
  }

  depends_on = [aws_s3_bucket_policy.portfolio]
}
