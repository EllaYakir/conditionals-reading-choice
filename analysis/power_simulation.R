# Power simulation for the main experiment.
# Question: how many runs per cell per scenario give at least 80% power for H1?

suppressPackageStartupMessages(library(blme))  # also loads lme4

# Generate one fake dataset for the critical 2 (rule) x 2 (framing) cells.
#
# rates:       assumed violation rates in a typical scenario, a named vector:
#              only_if_neutral, only_if_motivational, if_neutral, if_motivational
# n_scenarios: number of scenarios
# n_runs:      runs per cell per scenario
# scenario_sd: how much scenarios differ (SD in log-odds); the same value is
#              used for the intercept and for the three slopes
#
# Returns one row per scenario and cell, with the number of violations.
simulate_data <- function(rates, n_scenarios, n_runs, scenario_sd) {
  # Turn the four rates into the model's coefficients (in log-odds).
  # These are the same contrasts as the +-0.5 sum coding in the plan.
  log_odds <- qlogis(rates)
  framing_effect_if <- log_odds[["if_motivational"]] - log_odds[["if_neutral"]]
  framing_effect_only_if <- log_odds[["only_if_motivational"]] - log_odds[["only_if_neutral"]]
  rule_effect_motivational <- log_odds[["if_motivational"]] - log_odds[["only_if_motivational"]]
  rule_effect_neutral <- log_odds[["if_neutral"]] - log_odds[["only_if_neutral"]]

  intercept <- mean(log_odds)
  rule_effect <- (rule_effect_motivational + rule_effect_neutral) / 2  # H3
  framing_effect <- (framing_effect_if + framing_effect_only_if) / 2   # H2
  interaction <- framing_effect_if - framing_effect_only_if            # H1

  # Every scenario has all four cells.
  d <- expand.grid(
    scenario = 1:n_scenarios,
    rule_c = c(-0.5, 0.5),     # only_if, if
    framing_c = c(-0.5, 0.5)   # neutral, motivational
  )

  # Each scenario gets its own random deviation from each coefficient.
  deviation <- function() rnorm(n_scenarios, mean = 0, sd = scenario_sd)[d$scenario]
  cell_log_odds <-
    (intercept + deviation()) +
    (rule_effect + deviation()) * d$rule_c +
    (framing_effect + deviation()) * d$framing_c +
    (interaction + deviation()) * d$rule_c * d$framing_c

  d$n_runs <- n_runs
  d$violations <- rbinom(nrow(d), size = n_runs, prob = plogis(cell_log_odds))
  d$scenario <- factor(d$scenario)
  d
}

# Choose which random slope to drop next: the one with the smallest SD.
# SDs below 0.001 count as 0 (the optimizer never returns exactly 0). Ties are
# broken in the plan's order: rule x framing first, then framing, then rule.
#
# slope_sds: named vector of SDs, for the slopes that are still in the model
slope_to_drop <- function(slope_sds) {
  tie_order <- c("rule_c:framing_c", "framing_c", "rule_c")
  slope_sds[slope_sds < 0.001] <- 0
  slope_sds <- slope_sds[intersect(tie_order, names(slope_sds))]
  names(slope_sds)[which.min(slope_sds)]  # which.min takes the first of any ties
}

# Fit the planned model with one given set of random effects.
#
# random_effects:    the random part of the formula, as text
# default_cov_prior: FALSE = no prior on the random effects (the plan);
#                    TRUE = bglmer's default prior, only for comparison
#
# Returns the fitted model, or NULL if fitting stopped with an error.
fit_once <- function(d, random_effects, default_cov_prior = FALSE) {
  formula <- as.formula(paste(
    "cbind(violations, n_runs - violations) ~ rule_c * framing_c +", random_effects
  ))
  # Warnings are silenced here because is_good_fit() checks for the same problems.
  # normal(sd = 2.5), not normal(0, 2.5): blme would read the 0 as the intercept's SD.
  tryCatch(
    suppressWarnings(suppressMessages(
      if (default_cov_prior) {
        bglmer(formula, data = d, family = binomial,
               fixef.prior = normal(sd = 2.5))
      } else {
        bglmer(formula, data = d, family = binomial,
               cov.prior = NULL, fixef.prior = normal(sd = 2.5))
      }
    )),
    error = function(e) NULL
  )
}

# A fit is good if it ran, converged without warnings and is not singular.
is_good_fit <- function(fit) {
  !is.null(fit) &&
    fit@optinfo$conv$opt == 0 &&
    is.null(fit@optinfo$conv$lme4$messages) &&
    !isSingular(fit)
}

# Fit the maximal model and simplify it with the plan's reduction steps.
#
# Returns one row: estimates and two-sided Wald p-values for H1-H3, the random
# effects in the final model, and whether the final fit was good.
fit_model <- function(d, default_cov_prior = FALSE) {
  # Maximal model: all random effects and their correlations.
  random_effects <- "(1 + rule_c * framing_c | scenario)"
  fit <- fit_once(d, random_effects, default_cov_prior)

  # Step 1: remove the correlations. Step 2: drop slopes one at a time.
  # Step 3: if no slopes are left, keep the random intercept whatever its variance.
  slopes <- c("rule_c", "framing_c", "rule_c:framing_c")
  correlations_removed <- FALSE
  while (!is_good_fit(fit) && length(slopes) > 0) {
    if (!correlations_removed) {
      correlations_removed <- TRUE
    } else {
      # After an error there are no SDs, so treat them as tied.
      slope_sds <- setNames(rep(0, length(slopes)), slopes)
      if (!is.null(fit)) {
        sds <- as.data.frame(VarCorr(fit))
        slope_sds <- setNames(sds$sdcor, sds$var1)[slopes]
      }
      slopes <- setdiff(slopes, slope_to_drop(slope_sds))
    }
    random_effects <- paste(
      c("(1 | scenario)", sprintf("(0 + %s | scenario)", slopes)), collapse = " + "
    )
    fit <- fit_once(d, random_effects, default_cov_prior)
  }

  result <- data.frame(
    est_H1 = NA, est_H2 = NA, est_H3 = NA, p_H1 = NA, p_H2 = NA, p_H3 = NA,
    random_effects = random_effects, good_fit = is_good_fit(fit)
  )
  if (!is.null(fit)) {
    coefs <- coef(summary(fit))[c("rule_c:framing_c", "framing_c", "rule_c"), ]
    result[c("est_H1", "est_H2", "est_H3")] <- coefs[, "Estimate"]
    result[c("p_H1", "p_H2", "p_H3")] <- coefs[, "Pr(>|z|)"]
  }
  result
}

# Repeat "generate a dataset, fit the model" many times and calculate power.
#
# n_datasets: how many fake datasets to generate
# seed:       dataset number k uses seed + k, so results are reproducible and
#             don't depend on n_cores
# n_cores:    how many datasets to process at the same time
# (the other arguments are explained in simulate_data and fit_once)
#
# Returns one row:
#   power_H1..H3:          share of datasets with p < 0.05 in the predicted
#                          direction (an opposite effect doesn't support H1-H3)
#   significant_H1:        share with p < 0.05 in either direction; when there is
#                          no true interaction, this is the false-positive rate
#   good_fit:              share whose final model was a good fit
#   interaction_slope_kept: share whose final model kept the rule x framing slope
#   failed:                number of datasets with no estimates at all; they count
#                          as not significant
estimate_power <- function(rates, n_scenarios, n_runs, scenario_sd, n_datasets,
                           default_cov_prior = FALSE, seed = 1, n_cores = 6) {
  one_dataset <- function(k) {
    set.seed(seed + k)
    d <- simulate_data(rates, n_scenarios, n_runs, scenario_sd)
    fit_model(d, default_cov_prior)
  }
  results <- parallel::mclapply(1:n_datasets, one_dataset, mc.cores = n_cores)
  # If a parallel process crashed, stop instead of silently losing datasets.
  stopifnot(all(sapply(results, is.data.frame)))
  results <- do.call(rbind, results)

  significant <- function(p) !is.na(p) & p < 0.05
  supports <- function(p, estimate) significant(p) & estimate > 0
  data.frame(
    n_runs = n_runs,
    scenario_sd = scenario_sd,
    default_cov_prior = default_cov_prior,
    n_datasets = n_datasets,
    power_H1 = mean(supports(results$p_H1, results$est_H1)),
    power_H2 = mean(supports(results$p_H2, results$est_H2)),
    power_H3 = mean(supports(results$p_H3, results$est_H3)),
    significant_H1 = mean(significant(results$p_H1)),
    good_fit = mean(results$good_fit),
    interaction_slope_kept = mean(
      grepl("rule_c:framing_c", results$random_effects, fixed = TRUE) |
        grepl("rule_c * framing_c", results$random_effects, fixed = TRUE)
    ),
    failed = sum(is.na(results$p_H1))
  )
}
