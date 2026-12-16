locals {
  wildcard_domain = "*.${var.portfolio_domain}"
  origin_id       = "published-portfolios"
  certificate_arn = var.certificate_arn != null ? var.certificate_arn : aws_acm_certificate_validation.portfolio[0].certificate_arn

  slug_pattern = jsondecode(file("${path.module}/../../../contracts/schemas/common/fields.schema.json"))["$defs"].slug.pattern
  # AWS-managed CachingDisabled policy. It includes no viewer headers, cookies or query strings.
  caching_disabled_policy_id = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
}

resource "aws_s3_bucket" "portfolio" {
  bucket = var.bucket_name
}

resource "aws_s3_bucket_public_access_block" "portfolio" {
  bucket = aws_s3_bucket.portfolio.id

  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "portfolio" {
  bucket = aws_s3_bucket.portfolio.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_policy" "portfolio" {
  bucket = aws_s3_bucket.portfolio.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowPortfolioDistributionRead"
      Effect    = "Allow"
      Principal = { Service = "cloudfront.amazonaws.com" }
      Action    = "s3:GetObject"
      Resource  = "${aws_s3_bucket.portfolio.arn}/*/*"
      Condition = {
        StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.portfolio.arn }
      }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.portfolio, aws_s3_bucket_ownership_controls.portfolio]
}

resource "aws_cloudfront_origin_access_control" "portfolio" {
  name                              = "${var.name_prefix}-portfolio-s3"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_function" "portfolio" {
  name    = "${var.name_prefix}-portfolio-routing"
  runtime = "cloudfront-js-2.0"
  publish = true
  code = templatefile("${path.module}/functions/viewer-request.js.tftpl", {
    domain       = jsonencode(var.portfolio_domain)
    origin_id    = jsonencode(local.origin_id)
    slug_pattern = jsonencode(local.slug_pattern)
  })
}

resource "aws_cloudfront_response_headers_policy" "portfolio" {
  name = "${var.name_prefix}-portfolio-headers"

  custom_headers_config {
    items {
      header   = "Cache-Control"
      value    = "no-cache"
      override = true
    }
  }

  remove_headers_config {
    items {
      header = "Set-Cookie"
    }
  }

  security_headers_config {
    content_security_policy {
      content_security_policy = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
      override                = true
    }

    content_type_options {
      override = true
    }

    referrer_policy {
      referrer_policy = "no-referrer"
      override        = true
    }
  }
}

resource "aws_cloudfront_distribution" "portfolio" {
  enabled         = true
  is_ipv6_enabled = true
  aliases         = [local.wildcard_domain]

  origin {
    origin_id                = local.origin_id
    domain_name              = aws_s3_bucket.portfolio.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.portfolio.id
  }

  default_cache_behavior {
    target_origin_id           = local.origin_id
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = local.caching_disabled_policy_id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.portfolio.id

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.portfolio.arn
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    acm_certificate_arn      = local.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }
}
