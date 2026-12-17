#!/usr/bin/env python3
# Copyright (c) 2021 Red Hat, Inc.
# Copyright Contributors to the Open Cluster Management project
# Assumes: Python 3.6+

"""
Shared utilities for bundle-generation chart generators.

This module provides the single, canonical implementation of functions
that were previously duplicated (and diverging) between generate-charts.py
and bundles-to-charts.py.  Both scripts import from here so that
resource_kinds tables, template discovery, image rewriting, and Helm
flow-control injection are defined once.
"""

import logging
import os
import re

import yaml
from packaging import version

# ---------------------------------------------------------------------------
# Canonical resource kind tables (superset of both scripts)
# ---------------------------------------------------------------------------

RESOURCE_KINDS = [
    "AddOnTemplate", "Certificate", "ClusterManagementAddOn",
    "ClusterRole", "ClusterRoleBinding", "ConfigMap", "ConsolePlugin",
    "Deployment", "Issuer", "Job", "ManagedClusterSetBinding",
    "MulticlusterRoleAssignment", "MutatingWebhookConfiguration",
    "NetworkPolicy", "PersistentVolumeClaim", "Placement",
    "PodDisruptionBudget", "Role", "RoleBinding", "Route", "Secret",
    "Service", "StatefulSet", "ValidatingWebhookConfiguration",
    "VerticalPodAutoscaler",
]

NAMESPACE_SCOPED_KINDS = [
    "Certificate", "ConfigMap", "Deployment", "Issuer", "Job",
    "ManagedClusterSetBinding", "MulticlusterRoleAssignment",
    "NetworkPolicy", "PersistentVolumeClaim", "Placement",
    "PodDisruptionBudget", "Role", "RoleBinding", "Route", "Secret",
    "Service", "StatefulSet", "VerticalPodAutoscaler",
]


# ---------------------------------------------------------------------------
# Unified version compatibility check
# ---------------------------------------------------------------------------

def is_version_compatible(branch, min_release_version, min_backplane_version,
                          min_ocm_version, enforce_master_check=True):
    """Determine whether a branch meets a minimum version threshold.

    Returns True when the branch version is at or above the stated
    minimums.  ``"main"`` and ``"master"`` are treated as trunk and
    return ``enforce_master_check``.
    """
    acm_release_version = os.getenv('ACM_RELEASE_VERSION')
    mce_release_version = os.getenv('MCE_RELEASE_VERSION')

    if not acm_release_version and not mce_release_version:
        pattern = r'(\d+\.\d+)'

        if branch in ("main", "master"):
            return bool(enforce_master_check)

        match = re.search(pattern, branch)
        if match:
            v = match.group(1)
            branch_version = version.Version(v)

            if "release-ocm" in branch:
                min_branch_version = version.Version(min_ocm_version)
            elif "release" in branch:
                min_branch_version = version.Version(min_release_version)
            elif "backplane" in branch or "mce" in branch:
                min_branch_version = version.Version(min_backplane_version)
            else:
                logging.error("Unrecognized branch type for branch: %s", branch)
                return False

            return branch_version >= min_branch_version
        else:
            logging.error("Version not found in branch: %s", branch)
            return False

    return bool(
        acm_release_version
        and version.Version(acm_release_version)
        >= version.Version(min_release_version)
        or mce_release_version
        and version.Version(mce_release_version)
        >= version.Version(min_backplane_version)
    )


# ---------------------------------------------------------------------------
# Unified find_templates_of_type
# ---------------------------------------------------------------------------

def find_templates_of_type(helmChart, kind, branch=None):
    """Return filepaths of templates matching a given resource Kind.

    Supports multi-document YAML files when *branch* triggers version
    gating (ACM 2.16+ / MCE 2.11+).  When *branch* is ``None`` or
    the version is too old, falls back to single-document parsing.
    """
    resources = []
    templates_dir = os.path.join(helmChart, "templates")
    if not os.path.isdir(templates_dir):
        return resources
    for filename in os.listdir(templates_dir):
        if not filename.endswith((".yaml", ".yml")):
            continue
        filePath = os.path.join(templates_dir, filename)
        with open(filePath, 'r', encoding='utf-8') as f:
            try:
                if branch is not None and is_version_compatible(
                    branch, '2.16', '2.11', '2.16'
                ):
                    docs = list(yaml.safe_load_all(f))
                else:
                    single_doc = yaml.safe_load(f)
                    docs = [single_doc] if single_doc else []
                for doc in docs:
                    if isinstance(doc, dict) and doc.get('kind') == kind:
                        resources.append(filePath)
                        break
            except yaml.YAMLError:
                continue
    return resources


def load_template_documents(template_path, branch=None):
    """Load the YAML document(s) from *template_path*.

    Multi-document files are only split when the target release supports it
    (ACM 2.16+ / MCE 2.11+); older releases keep the historical
    single-document behavior so existing charts are unaffected.
    """
    with open(template_path, 'r', encoding='utf-8') as f:
        if branch is not None and is_version_compatible(
            branch, '2.16', '2.11', '2.16'
        ):
            return list(yaml.safe_load_all(f))
        single_doc = yaml.safe_load(f)
        return [single_doc] if single_doc is not None else []


def write_template_documents(template_path, documents, **dump_kwargs):
    """Write *documents* back to *template_path*.

    A single document is written with ``yaml.dump`` (byte-for-byte compatible
    with the pre-multi-doc behavior); multiple documents use ``yaml.dump_all``.
    """
    with open(template_path, 'w', encoding='utf-8') as f:
        if len(documents) == 1:
            yaml.dump(documents[0], f, **dump_kwargs)
        else:
            yaml.dump_all(documents, f, **dump_kwargs)


# ---------------------------------------------------------------------------
# Shared image-reference helpers
# ---------------------------------------------------------------------------

def split_at(the_str, the_delim, favor_right=True):
    """Split a string at a delimiter; if absent, treat as all-left or all-right."""
    split_pos = the_str.find(the_delim)
    if split_pos > 0:
        return the_str[:split_pos], the_str[split_pos + 1:]
    if favor_right:
        return None, the_str
    return the_str, None


def parse_image_ref(image_ref):
    """Parse a container image reference into its components."""
    parsed_ref = {}
    remaining_ref = image_ref

    at_pos = remaining_ref.rfind("@")
    if at_pos > 0:
        parsed_ref["digest"] = remaining_ref[at_pos + 1:]
        remaining_ref = remaining_ref[:at_pos]
    else:
        parsed_ref["digest"] = None

    colon_pos = remaining_ref.rfind(":")
    if colon_pos > 0 and colon_pos > remaining_ref.rfind("/"):
        parsed_ref["tag"] = remaining_ref[colon_pos + 1:]
        remaining_ref = remaining_ref[:colon_pos]
    else:
        parsed_ref["tag"] = None

    slash_pos = remaining_ref.rfind("/")
    if slash_pos > 0:
        parsed_ref["repository"] = remaining_ref[slash_pos + 1:]
        rgy_and_ns = remaining_ref[:slash_pos]
    else:
        parsed_ref["repository"] = remaining_ref
        rgy_and_ns = "localhost"
    parsed_ref["registry_and_namespace"] = rgy_and_ns

    rgy, ns = split_at(rgy_and_ns, "/", favor_right=False)
    parsed_ref["registry"] = rgy
    parsed_ref["namespace"] = ns or ""

    slash_pos = image_ref.rfind("/")
    parsed_ref["repository_and_suffix"] = (
        image_ref[slash_pos + 1:] if slash_pos > 0 else image_ref
    )
    return parsed_ref


def env_value_looks_like_image_ref(value):
    """True when a string looks like a container image reference."""
    if not isinstance(value, str) or not value:
        return False
    return "/" in value and (":" in value or "@" in value)


def is_escaped_template_variable(image_value):
    """True when *image_value* is an escaped Go template variable.

    Upstream operators may use Go template variables like ``{{CONTROLLER_IMAGE}}``
    in container ``image:`` fields.  The multiclusterhub-operator config escapes
    these to ``{{ `{{CONTROLLER_IMAGE}}` }}`` via ``escape-template-variables``.
    These escaped values are not real image references and must be skipped during
    image-mapping validation.
    """
    if not isinstance(image_value, str):
        return False
    return bool(re.fullmatch(r'\{\{\s*`\{\{.*?\}\}`\s*\}\}', image_value.strip()))


def lookup_image_key(repository, image_key_mapping):
    """Look up a repository in the image-key mapping."""
    return image_key_mapping.get(repository)


def format_image_mapping_error(operator_name, file_path, field, repository):
    """Format a consistent error message for missing image-key mappings."""
    return (
        f"[{operator_name}] No image key mapping for repository '{repository}' "
        f"in {field} ({file_path})"
    )


# ---------------------------------------------------------------------------
# Unified image-reference rewriting
# ---------------------------------------------------------------------------

def fix_image_references(helmChart, imageKeyMapping, branch=None,
                         operator_name=None, apply=True):
    """Rewrite container image: fields in Deployments/Jobs/StatefulSets.

    Returns a list of error strings (empty on success).
    When *apply* is False, validates mappings without writing files.
    """
    logging.info("Fixing image and pull policy references in deployments and values.yaml ...")
    valuesYaml = os.path.join(helmChart, "values.yaml")

    if not os.path.exists(valuesYaml):
        logging.error("%s does not exist. Skipping image and pull policy updates.", valuesYaml)
        return []

    with open(valuesYaml, 'r', encoding='utf-8') as f:
        values = yaml.safe_load(f)

    resource_kinds = ["Deployment", "Job", "StatefulSet"]
    errors = []
    pending_updates = {}  # keyed by template_path to avoid cross-kind overwrites
    imageKeys = []

    for kind in resource_kinds:
        resource_templates = find_templates_of_type(helmChart, kind, branch)
        for template_path in resource_templates:
            if template_path in pending_updates:
                documents = pending_updates[template_path]
            else:
                documents = load_template_documents(template_path, branch)
            for resource_data in documents:
                if not isinstance(resource_data, dict) or resource_data.get('kind') != kind:
                    continue

                for container_section in ('containers', 'initContainers'):
                    containers = (
                        resource_data.get('spec', {})
                        .get('template', {})
                        .get('spec', {})
                        .get(container_section, [])
                    )
                    if not containers:
                        continue
                    for container in containers:
                        if 'image' not in container:
                            continue
                        if is_escaped_template_variable(container['image']):
                            logging.debug("Skipping escaped template variable in image field: %s", container['image'])
                            continue
                        repository = parse_image_ref(container['image'])["repository"]
                        container_name = container.get('name', 'unknown')
                        image_key = lookup_image_key(repository, imageKeyMapping)
                        if image_key is None:
                            label = operator_name or os.path.basename(helmChart)
                            errors.append(format_image_mapping_error(
                                label,
                                os.path.relpath(template_path, helmChart),
                                f"container[{container_name}].image",
                                repository,
                            ))
                            logging.error(errors[-1])
                            continue
                        imageKeys.append(image_key)
                        if apply:
                            container['image'] = "{{ .Values.global.imageOverrides." + image_key + " }}"
                            container['imagePullPolicy'] = "{{ .Values.global.pullPolicy }}"

                    # Handle --agent-image-name args for init containers in Deployments
                    if container_section == 'initContainers' and kind == "Deployment" and apply and not errors and imageKeys:
                        for container in containers:
                            args = container.get('args', [])
                            refreshed_args = []
                            for arg in args:
                                if "--agent-image-name" not in arg:
                                    refreshed_args.append(arg)
                                else:
                                    refreshed_args.append(
                                        "--agent-image-name={{ .Values.global.imageOverrides."
                                        + imageKeys[-1] + " }}"
                                    )
                            container['args'] = refreshed_args

            if apply and not errors:
                pending_updates[template_path] = documents

    if errors or not apply:
        return errors

    for template_path, documents in pending_updates.items():
        write_template_documents(template_path, documents, width=float("inf"), sort_keys=True)

    try:
        del values['global']['imageOverrides']['imageOverride']
    except KeyError:
        pass
    for imageKey in imageKeys:
        values['global']['imageOverrides'][imageKey] = ""
    with open(valuesYaml, 'w', encoding='utf-8') as f:
        yaml.dump(values, f, width=float("inf"), sort_keys=True)
    logging.info("Image references and pull policy in deployments and values.yaml updated successfully.\n")
    return errors


def fix_env_var_image_references(helmChart, imageKeyMapping, branch=None,
                                 operator_name=None, apply=True,
                                 envImageMappings=None):
    """Rewrite env var image references in Deployments.

    Returns a list of error strings (empty on success).
    When *apply* is False, validates mappings without writing files.
    Env vars using ``valueFrom`` are silently skipped.
    """
    logging.info("Fixing image references in container 'env' section in deployments and values.yaml ...")
    envImageMappings = envImageMappings or {}
    valuesYaml = os.path.join(helmChart, "values.yaml")

    if not os.path.exists(valuesYaml):
        logging.error("%s does not exist. Skipping environment variable image reference updates.", valuesYaml)
        return []

    deployments = find_templates_of_type(helmChart, 'Deployment', branch)
    label = operator_name or os.path.basename(helmChart)
    errors = []
    pending_updates = []
    imageKeys = []

    for deployment in deployments:
        documents = load_template_documents(deployment, branch)
        for deploy in documents:
            if not isinstance(deploy, dict) or deploy.get('kind') != 'Deployment':
                continue

            containers = (
                deploy.get('spec', {})
                .get('template', {})
                .get('spec', {})
                .get('containers', [])
            )
            for container in containers:
                if 'env' not in container:
                    continue
                for env in container['env']:
                    env_var_name = env['name']
                    # Skip valueFrom entries (fieldRef, secretKeyRef, etc.)
                    if 'value' not in env:
                        if 'valueFrom' in env:
                            logging.info(
                                "[%s] Skipping env var '%s' in %s -- uses valueFrom, not a literal value",
                                label, env_var_name,
                                os.path.relpath(deployment, helmChart),
                            )
                        continue
                    explicit_key = envImageMappings.get(env_var_name)
                    if explicit_key is None and not env_var_name.endswith('_IMAGE'):
                        if env_value_looks_like_image_ref(env.get('value')):
                            logging.warning(
                                "[%s] Skipping image-like env var '%s' in %s; "
                                "add it to envImageMappings to template it",
                                label, env_var_name,
                                os.path.relpath(deployment, helmChart),
                            )
                        continue
                    repository = parse_image_ref(env['value'])['repository']
                    if explicit_key is not None:
                        if explicit_key not in imageKeyMapping.values():
                            errors.append(
                                f"[{label}] envImageMappings entry '{env_var_name}' maps to unknown "
                                f"image key '{explicit_key}' in {os.path.relpath(deployment, helmChart)}; "
                                f"expected one of the imageMappings values"
                            )
                            logging.error(errors[-1])
                            continue
                        repository_key = lookup_image_key(repository, imageKeyMapping)
                        if repository_key is not None and repository_key != explicit_key:
                            logging.warning(
                                "envImageMappings entry '%s' -> '%s' overrides repository mapping '%s' for image '%s'",
                                env_var_name, explicit_key, repository_key, repository,
                            )
                        image_key = explicit_key
                    else:
                        image_key = lookup_image_key(repository, imageKeyMapping)
                        if image_key is None:
                            errors.append(format_image_mapping_error(
                                label,
                                os.path.relpath(deployment, helmChart),
                                f"env.{env_var_name}",
                                repository,
                            ))
                            logging.error(errors[-1])
                            continue
                    imageKeys.append(image_key)
                    if apply:
                        env['value'] = "{{ .Values.global.imageOverrides." + image_key + " }}"

        if apply:
            pending_updates.append((deployment, documents))

    if errors or not apply:
        return errors

    for deployment, documents in pending_updates:
        write_template_documents(deployment, documents, width=float("inf"), sort_keys=True)

    with open(valuesYaml, 'r', encoding='utf-8') as f:
        values = yaml.safe_load(f)
    for imageKey in imageKeys:
        values['global']['imageOverrides'][imageKey] = ""
    with open(valuesYaml, 'w', encoding='utf-8') as f:
        yaml.dump(values, f, width=float("inf"), sort_keys=True)
    logging.info("Image container env references in deployments and values.yaml updated successfully.\n")
    return errors


def fix_addon_template_image_references(helmChart, imageKeyMapping, branch=None,
                                        operator_name=None, apply=True):
    """Rewrite image references inside AddOnTemplate manifests.

    Handles Deployment and Job manifests within the AddOnTemplate's
    agentSpec.workload.manifests.
    Returns a list of error strings (empty on success).
    """
    logging.info("Fixing image references in addon templates and values.yaml ...")
    addonTemplates = find_templates_of_type(helmChart, 'AddOnTemplate', branch)
    label = operator_name or os.path.basename(helmChart)
    errors = []
    all_imageKeys = []
    pending_updates = []

    for addonTemplate in addonTemplates:
        with open(addonTemplate, 'r', encoding='utf-8') as f:
            if branch is not None and is_version_compatible(branch, '2.16', '2.11', '2.16'):
                docs = list(yaml.safe_load_all(f))
            else:
                single_doc = yaml.safe_load(f)
                docs = [single_doc] if single_doc else []

        for templateContent in docs:
            if not templateContent or templateContent.get('kind') != 'AddOnTemplate':
                continue
            agentSpec = templateContent.get('spec', {}).get('agentSpec', {})
            if 'workload' not in agentSpec:
                continue
            workload = agentSpec['workload']
            if 'manifests' not in workload:
                continue
            for manifest in workload['manifests']:
                if manifest.get('kind') not in ('Deployment', 'Job'):
                    continue
                manifest_kind = manifest['kind']
                manifest_name = manifest.get('metadata', {}).get('name', 'unknown')
                containers = (
                    manifest.get('spec', {})
                    .get('template', {})
                    .get('spec', {})
                    .get('containers', [])
                )
                for container in containers:
                    if 'image' not in container:
                        continue
                    if is_escaped_template_variable(container['image']):
                        logging.debug("Skipping escaped template variable in image field: %s", container['image'])
                        continue
                    repository = parse_image_ref(container['image'])["repository"]
                    container_name = container.get('name', 'unknown')
                    image_key = lookup_image_key(repository, imageKeyMapping)
                    if image_key is None:
                        errors.append(format_image_mapping_error(
                            label,
                            os.path.relpath(addonTemplate, helmChart),
                            f"{manifest_kind}[{manifest_name}].container[{container_name}].image",
                            repository,
                        ))
                        logging.error(errors[-1])
                        continue
                    all_imageKeys.append(image_key)
                    if apply:
                        container['image'] = "{{ .Values.global.imageOverrides." + image_key + " }}"

        if apply:
            pending_updates.append((addonTemplate, docs))

    if errors or not apply:
        return errors

    if not all_imageKeys:
        return errors

    for addonTemplate, docs in pending_updates:
        with open(addonTemplate, 'w', encoding='utf-8') as f:
            yaml.dump_all(docs, f, width=float("inf"), sort_keys=True)
        logging.info("AddOnTemplate updated with image override successfully.")

    valuesYaml = os.path.join(helmChart, "values.yaml")
    with open(valuesYaml, 'r', encoding='utf-8') as f:
        values = yaml.safe_load(f)
    try:
        del values['global']['imageOverrides']['imageOverride']
    except KeyError:
        pass
    for imageKey in all_imageKeys:
        values['global']['imageOverrides'][imageKey] = ""
    with open(valuesYaml, 'w', encoding='utf-8') as f:
        yaml.dump(values, f, width=float("inf"), sort_keys=True)
    logging.info("Image references in addon templates and values.yaml updated successfully.\n")
    return errors


# ---------------------------------------------------------------------------
# Unified Helm flow-control injection
# ---------------------------------------------------------------------------

def insertFlowControlIfAround(lines_list, first_line_index, last_line_index,
                              if_condition):
    """Insert Helm if/end around first_line..last_line without shifting indices."""
    lines_list[first_line_index] = (
        f"{{{{- if {if_condition} }}}}\n{lines_list[first_line_index]}"
    )
    lines_list[last_line_index] = (
        f"{lines_list[last_line_index]}{{{{- end }}}}\n"
    )


def inject_helm_flow_control(deployment, branch, sizes=None):
    """Inject Helm flow control for nodeSelector, proxy, tolerations, seccomp, and sizes.

    This is the single converged implementation.  Key behaviours preserved:
    - sizes.yaml resource injection (from bundles-to-charts)
    - ``"- env:"`` detection (from generate-charts)
    - ``semverCompare`` guard with ``prev_line`` check (from generate-charts)
    - File is written **once** after the loop (O(n) not O(n^2))
    """
    logging.info("Adding Helm flow control for NodeSelector, Proxy Overrides, and SeccompProfile ...")

    # Load the deployment YAML for sizes matching (only if sizes provided)
    deployx = None
    if sizes:
        with open(deployment, 'r', encoding='utf-8') as f:
            deployx = yaml.safe_load(f)

    with open(deployment, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    for i, line in enumerate(lines):
        stripped = line.strip()

        if stripped == "nodeSelector: ''":
            lines[i] = (
                "{{- with .Values.hubconfig.nodeSelector }}\n"
                "      nodeSelector:\n"
                "{{ toYaml . | indent 8 }}\n"
                "{{- end }}\n"
            )

        if stripped == "imagePullSecrets: ''":
            lines[i] = (
                "{{- if .Values.global.pullSecret }}\n"
                "      imagePullSecrets:\n"
                "      - name: {{ .Values.global.pullSecret }}\n"
                "{{- end }}\n"
            )

        if stripped == "tolerations: ''":
            lines[i] = (
                "{{- with .Values.hubconfig.tolerations }}\n"
                "      tolerations:\n"
                "      {{- range . }}\n"
                "      - {{ if .Key }} key: {{ .Key }} {{- end }}\n"
                "        {{ if .Operator }} operator: {{ .Operator }} {{- end }}\n"
                "        {{ if .Value }} value: {{ .Value }} {{- end }}\n"
                "        {{ if .Effect }} effect: {{ .Effect }} {{- end }}\n"
                "        {{ if .TolerationSeconds }} tolerationSeconds: {{ .TolerationSeconds }} {{- end }}\n"
                "        {{- end }}\n"
                "{{- end }}\n"
            )

        # Detect env: with all variants (including "- env:" from generate-charts)
        if stripped in ("env:", "- env:", "env: {}", "env: []"):
            # Preserve the original indentation and YAML list marker prefix.
            # When a container's first field is `env`, the line reads
            # "        - env:" — the `- ` list marker must be kept or the
            # rendered YAML is structurally broken.
            leading = line[: len(line) - len(line.lstrip())]
            if stripped.startswith("- "):
                prefix = leading + "- "
                # Indent child keys relative to the `- ` item
                child_indent = leading + "  "
            else:
                prefix = leading
                child_indent = leading
            lines[i] = (
                f"{prefix}env:\n"
                "{{- if .Values.hubconfig.proxyConfigs }}\n"
                f"{child_indent}- name: HTTP_PROXY\n"
                f"{child_indent}  value: {{{{ .Values.hubconfig.proxyConfigs.HTTP_PROXY }}}}\n"
                f"{child_indent}- name: HTTPS_PROXY\n"
                f"{child_indent}  value: {{{{ .Values.hubconfig.proxyConfigs.HTTPS_PROXY }}}}\n"
                f"{child_indent}- name: NO_PROXY\n"
                f"{child_indent}  value: {{{{ .Values.hubconfig.proxyConfigs.NO_PROXY }}}}\n"
                "{{- end }}\n"
            )

        if is_version_compatible(branch, '9.9', '9.9', '9.9', False):
            if 'replicas:' in stripped:
                lines[i] = "  replicas: {{ .Values.hubconfig.replicaCount }}\n"

        # Sizes.yaml resource injection (from bundles-to-charts)
        if sizes and deployx:
            for sizDeployment in sizes.get("deployments", []):
                if sizDeployment["name"] == deployx.get("metadata", {}).get("name"):
                    for container in sizDeployment["containers"]:
                        if stripped == "resources: REPLACE-" + container["name"]:
                            lines[i] = (
                                "        resources:\n"
                                '{{-  if eq .values.hubconfig.hubSize "Small" }}\n'
                                "          limits:\n"
                                "            cpu: " + container["Small"]["limits"]["cpu"] + "\n"
                                "            memory: " + container["Small"]["limits"]["memory"] + "\n"
                                "          requests:\n"
                                "            cpu: " + container["Small"]["requests"]["cpu"] + "\n"
                                "            memory: " + container["Small"]["requests"]["memory"] + "\n"
                                "{{- end }}\n"
                                '{{ if eq .values.hubconfig.hubSize "Medium" }}\n'
                                "          limits:\n"
                                "            cpu: " + container["Medium"]["limits"]["cpu"] + "\n"
                                "            memory: " + container["Medium"]["limits"]["memory"] + "\n"
                                "          requests:\n"
                                "            cpu: " + container["Medium"]["requests"]["cpu"] + "\n"
                                "            memory: " + container["Medium"]["requests"]["memory"] + "\n"
                                "{{- end }}\n"
                                '{{-  if eq .values.hubconfig.hubSize "Large" }}\n'
                                "          limits:\n"
                                "            cpu: " + container["Large"]["limits"]["cpu"] + "\n"
                                "            memory: " + container["Large"]["limits"]["memory"] + "\n"
                                "          requests:\n"
                                "            cpu: " + container["Large"]["requests"]["cpu"] + "\n"
                                "            memory: " + container["Large"]["requests"]["memory"] + "\n"
                                "{{- end }}\n"
                                '{{ if eq .values.hubconfig.hubSize "ExtraLarge" }}\n'
                                "          limits:\n"
                                "            cpu: " + container["ExtraLarge"]["limits"]["cpu"] + "\n"
                                "            memory: " + container["ExtraLarge"]["limits"]["memory"] + "\n"
                                "          requests:\n"
                                "            cpu: " + container["ExtraLarge"]["requests"]["cpu"] + "\n"
                                "            memory: " + container["ExtraLarge"]["requests"]["memory"] + "\n"
                                "{{- end }}\n"
                            )

        # seccompProfile with semverCompare guard and prev_line check
        if stripped == "seccompProfile:":
            next_line = lines[i + 1] if i + 1 < len(lines) else ""
            prev_line = lines[i - 1] if i > 0 else ""
            if (next_line.strip() == "type: RuntimeDefault"
                    and "semverCompare" not in prev_line):
                insertFlowControlIfAround(
                    lines, i, i + 1,
                    'semverCompare ">=4.11.0" .Values.hubconfig.ocpVersion',
                )
                if is_version_compatible(branch, '9.9', '2.7', '2.12'):
                    insertFlowControlIfAround(
                        lines, i, i + 1, ".Values.global.deployOnOCP",
                    )

    # -----------------------------------------------------------------
    # Second pass: replace static proxy env-var entries.
    #
    # When upstream templates already have populated env blocks with
    # static HTTP_PROXY, HTTPS_PROXY, or NO_PROXY entries, replace
    # those entries with the hubconfig proxyConfigs if/else pattern
    # (including a fallback NO_PROXY value from the original chart).
    # The first pass (bare-env injection above) handles empty env
    # blocks; this pass handles the populated-env case.
    # -----------------------------------------------------------------
    _PROXY_VAR_NAMES = frozenset({"HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"})
    _BLOCK_SCALAR_RE = re.compile(r'^[|>](?:[0-9]*[+-]?|[+-][0-9]*)\s*(#.*)?$')

    def _is_proxy_name_line(stripped, pname):
        """Check if a stripped line matches ``- name: <pname>``, optionally quoted."""
        return stripped in (f"- name: {pname}",
                            f'- name: "{pname}"',
                            f"- name: '{pname}'")

    def _next_field_idx(lines_list, after_idx):
        """Return index of the next non-comment, non-blank line, or None."""
        for k in range(after_idx + 1, min(after_idx + 5, len(lines_list))):
            kline = lines_list[k].strip()
            if not kline or kline.startswith('#'):
                continue
            return k
        return None

    def _block_scalar_span(lines_list, val_idx):
        """Return continuation-line indices for a block-scalar value.

        If the value at *val_idx* is not a block scalar, returns ``[]``.
        """
        val_stripped = lines_list[val_idx].strip()
        if not val_stripped.startswith("value:"):
            return []
        val_content = val_stripped.split("value:", 1)[1].strip()
        if not val_content or not _BLOCK_SCALAR_RE.match(val_content):
            return []
        val_line_indent = len(lines_list[val_idx]) - len(lines_list[val_idx].lstrip())
        continuations = []
        for k in range(val_idx + 1, len(lines_list)):
            k_line = lines_list[k]
            if not k_line.strip():
                continuations.append(k)
                continue
            if len(k_line) - len(k_line.lstrip()) > val_line_indent:
                continuations.append(k)
            else:
                break
        # Trim trailing blank lines outside the scalar.
        while continuations and not lines_list[continuations[-1]].strip():
            continuations.pop()
        return continuations

    # Build a set of line indices that sit inside a block-scalar span so
    # that text like ``- name: NO_PROXY`` embedded in a multi-line value
    # of a *different* env var is never mistaken for a real entry.
    _block_scalar_lines = set()
    for idx in range(len(lines)):
        if lines[idx].strip().startswith("value:"):
            for ci in _block_scalar_span(lines, idx):
                _block_scalar_lines.add(ci)

    # Compute which line indices fall within actual ``env:`` list ranges
    # so that text like ``- name: NO_PROXY`` inside annotation block
    # scalars or other non-env contexts is never scanned.
    _env_range_lines = set()
    for idx in range(len(lines)):
        stripped_line = lines[idx].strip()
        if stripped_line.startswith(("env:", "- env:")):
            env_indent = len(lines[idx]) - len(lines[idx].lstrip())
            for k in range(idx + 1, len(lines)):
                kline = lines[k]
                if not kline.strip():
                    _env_range_lines.add(k)
                    continue
                k_indent = len(kline) - len(kline.lstrip())
                if (k_indent > env_indent
                        or (k_indent == env_indent
                            and kline.lstrip().startswith("- "))):
                    _env_range_lines.add(k)
                else:
                    break

    # Collect static proxy entry positions.
    # Each entry is (name_idx, var_name, value_idx | None, [continuation_indices]).
    proxy_line_entries = []
    for idx in range(len(lines)):
        if idx in _block_scalar_lines:
            continue
        if idx not in _env_range_lines:
            continue
        s = lines[idx].strip()
        for pname in _PROXY_VAR_NAMES:
            if _is_proxy_name_line(s, pname):
                # Find the next significant line (skip comments/blanks).
                next_field = _next_field_idx(lines, idx)
                # Skip entries that use valueFrom instead of value.
                if (next_field is not None
                        and lines[next_field].strip().startswith("valueFrom:")):
                    break

                val_idx = None
                cont_lines = []
                if (next_field is not None
                        and lines[next_field].strip().startswith("value:")):
                    val_idx = next_field
                    cont_lines = _block_scalar_span(lines, val_idx)
                proxy_line_entries.append((idx, pname, val_idx, cont_lines))
                break

    if proxy_line_entries:
        # Group entries by container env-block boundaries.
        # A new group starts whenever an ``env:`` / ``- env:`` header or a
        # bare-env injection line sits between two consecutive entries.
        proxy_groups = []
        cur_group = [proxy_line_entries[0]]
        for entry in proxy_line_entries[1:]:
            prev = cur_group[-1]
            prev_last = (prev[3][-1] if prev[3]
                         else prev[2] if prev[2] is not None
                         else prev[0])
            has_boundary = False
            for j in range(prev_last + 1, entry[0]):
                line = lines[j]
                if not line.strip():
                    continue
                if j in _block_scalar_lines:
                    continue
                stripped = line.strip()
                if (stripped.startswith(("env:", "- env:"))
                        or "hubconfig.proxyConfigs" in line):
                    has_boundary = True
                    break
            if has_boundary:
                proxy_groups.append(cur_group)
                cur_group = [entry]
            else:
                cur_group.append(entry)
        proxy_groups.append(cur_group)

        for group in proxy_groups:
            # Extract the original NO_PROXY fallback value.
            no_proxy_fallback = "127.0.0.1,localhost"
            no_proxy_val_idx = None
            no_proxy_cont = []
            for _, pname, val_idx, cont in group:
                if pname == "NO_PROXY" and val_idx is not None:
                    no_proxy_val_idx = val_idx
                    no_proxy_cont = cont
                    val_stripped = lines[val_idx].strip()
                    if val_stripped.startswith("value:"):
                        raw = val_stripped.split("value:", 1)[1].strip()
                        # For simple scalars use raw; block indicators
                        # (|, >) are handled via the continuation lines.
                        if raw and not _BLOCK_SCALAR_RE.match(raw):
                            no_proxy_fallback = raw

            # Determine indentation from the first proxy entry.
            first_line = lines[group[0][0]]
            indent = first_line[: len(first_line) - len(first_line.lstrip())]
            value_indent = indent + "  "

            first_idx = group[0][0]
            entry_indent_len = len(indent)

            # Determine which proxy names already use valueFrom in the
            # same env block so they are not duplicated in the emission.
            last_entry = group[-1]
            last_idx = (last_entry[3][-1] if last_entry[3]
                        else last_entry[2] if last_entry[2] is not None
                        else last_entry[0])
            # Scan backwards to env: boundary.
            env_start = first_idx
            for j in range(first_idx - 1, max(first_idx - 50, -1), -1):
                line = lines[j]
                if not line.strip():
                    continue
                if ("hubconfig.proxyConfigs" in line
                        or line.strip().startswith(("env:", "- env:"))):
                    env_start = j + 1
                    break
                if len(line) - len(line.lstrip()) < entry_indent_len - 4:
                    env_start = j + 1
                    break
            # Scan forwards to next env:/container boundary.
            env_end = last_idx + 1
            for j in range(last_idx + 1, min(last_idx + 50, len(lines))):
                line = lines[j]
                if not line.strip():
                    continue
                stripped_j = line.strip()
                if (stripped_j.startswith(("env:", "- env:"))
                        or "hubconfig.proxyConfigs" in line
                        or len(line) - len(line.lstrip()) < entry_indent_len):
                    env_end = j
                    break
            else:
                env_end = min(last_idx + 50, len(lines))
            valuefrom_names = set()
            for j in range(env_start, env_end):
                if j in _block_scalar_lines:
                    continue
                sj = lines[j].strip()
                for pname in _PROXY_VAR_NAMES:
                    if _is_proxy_name_line(sj, pname):
                        next_vf = _next_field_idx(lines, j)
                        if (next_vf is not None
                                and lines[next_vf].strip().startswith("valueFrom:")):
                            valuefrom_names.add(pname)

            # Proxy names to emit in the if-block (exclude valueFrom ones).
            emit_names = [n for n in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY")
                          if n not in valuefrom_names]

            # Check whether the bare-env injection (first pass) already
            # added a proxyConfigs if-block above these entries.
            # Stop at env: boundaries to stay within the same container.
            bare_env_idx = None
            for j in range(first_idx - 1, max(first_idx - 50, -1), -1):
                line = lines[j]
                if not line.strip():
                    continue
                if "hubconfig.proxyConfigs" in line:
                    bare_env_idx = j
                    break
                stripped = line.strip()
                # Unmodified env: boundary — stop without match.
                if stripped.startswith(("env:", "- env:")):
                    break
                # Container boundary (much lower indent).
                line_indent_len = len(line) - len(line.lstrip())
                if line_indent_len < entry_indent_len - 4:
                    break

            # Build the NO_PROXY fallback text block.
            def _build_fallback(tgt_value_indent,
                                _cont=no_proxy_cont,
                                _val_idx=no_proxy_val_idx,
                                _fallback=no_proxy_fallback):
                if _val_idx is not None:
                    val_stripped = lines[_val_idx].strip()
                    val_content = (val_stripped.split("value:", 1)[1].strip()
                                   if val_stripped.startswith("value:") else "")
                    if _cont:
                        # Block scalar: preserve value header + continuations,
                        # re-indenting to the target level.
                        orig_ws = len(lines[_val_idx]) - len(
                            lines[_val_idx].lstrip()
                        )
                        delta = len(tgt_value_indent) - orig_ws
                        parts = []
                        for li in [_val_idx] + _cont:
                            orig = lines[li]
                            if not orig.strip():
                                parts.append("\n")
                                continue
                            ws = len(orig) - len(orig.lstrip())
                            parts.append(" " * max(0, ws + delta) + orig.lstrip())
                        return "".join(parts)
                    elif val_content and _BLOCK_SCALAR_RE.match(val_content):
                        # Empty block scalar (indicator with no body lines);
                        # preserve the indicator to keep the semantics.
                        return f"{tgt_value_indent}value: {val_content}\n"
                return f"{tgt_value_indent}value: {_fallback}\n"

            if bare_env_idx is not None:
                # The bare-env injection already emitted the {{- if }} block.
                # Extract the indent it used so the else block matches.
                for inj_line in lines[bare_env_idx].splitlines():
                    if "- name: HTTP_PROXY" in inj_line:
                        indent = inj_line[: len(inj_line) - len(inj_line.lstrip())]
                        value_indent = indent + "  "
                        break
                # Remove proxy names that have valueFrom from the injection
                # so the if-block does not duplicate them.
                if valuefrom_names:
                    inj_lines = lines[bare_env_idx].splitlines(keepends=True)
                    filtered = []
                    skip_value = False
                    for inj_line in inj_lines:
                        if skip_value:
                            skip_value = False
                            continue
                        should_skip = False
                        for vf_name in valuefrom_names:
                            if inj_line.strip() == f"- name: {vf_name}":
                                should_skip = True
                                skip_value = True
                                break
                        if not should_skip:
                            filtered.append(inj_line)
                    lines[bare_env_idx] = "".join(filtered)
                # Add else block only if NO_PROXY is not via valueFrom.
                if "NO_PROXY" not in valuefrom_names:
                    fallback_text = _build_fallback(value_indent)
                    old = lines[bare_env_idx]
                    end_pos = old.rfind("{{- end }}")
                    if end_pos != -1:
                        lines[bare_env_idx] = (
                            old[:end_pos]
                            + "{{- else }}\n"
                            + f"{indent}- name: NO_PROXY\n"
                            + fallback_text
                            + "{{- end }}\n"
                        )
                # Blank all static proxy entries and their continuations.
                for entry in group:
                    lines[entry[0]] = ""
                    if entry[2] is not None:
                        lines[entry[2]] = ""
                    for cl in entry[3]:
                        lines[cl] = ""
            else:
                # No bare-env injection above; emit the full if/else pattern.
                # Build if-block from emit_names (excludes valueFrom proxies).
                if_parts = []
                for ename in emit_names:
                    if_parts.append(
                        f"{indent}- name: {ename}\n"
                        f"{value_indent}value: "
                        f"{{{{ .Values.hubconfig.proxyConfigs.{ename} }}}}\n"
                    )
                # Else block only if NO_PROXY is not via valueFrom.
                if "NO_PROXY" not in valuefrom_names:
                    fallback_text = _build_fallback(value_indent)
                    else_text = (
                        "{{- else }}\n"
                        f"{indent}- name: NO_PROXY\n"
                        + fallback_text
                    )
                else:
                    else_text = ""
                lines[first_idx] = (
                    "{{- if .Values.hubconfig.proxyConfigs }}\n"
                    + "".join(if_parts)
                    + else_text
                    + "{{- end }}\n"
                )
                # Blank the first entry's value line and continuations.
                if group[0][2] is not None:
                    lines[group[0][2]] = ""
                for cl in group[0][3]:
                    lines[cl] = ""
                # Blank remaining entries.
                for entry in group[1:]:
                    lines[entry[0]] = ""
                    if entry[2] is not None:
                        lines[entry[2]] = ""
                    for cl in entry[3]:
                        lines[cl] = ""

    # Write once after the loop (not inside the loop)
    with open(deployment, 'w', encoding='utf-8') as f:
        f.writelines(lines)
    logging.info("Added Helm flow control for NodeSelector, Proxy, and SeccompProfile Overrides.\n")
