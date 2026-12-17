"""
Regression tests for ACM-48518 convergence of divergent logic.

Verifies that both scripts now share a single implementation from
chart_utils for:
  1. resource_kinds / namespace_scoped_kinds tables
  2. find_templates_of_type (branch, multi-doc, version gating)
  3. injectHelmFlowControl (sizes.yaml, env detection, write-once)
  4. Image reference rewriting (image:, env.value, AddOnTemplate)
"""

import inspect
import os
import tempfile
import unittest

import chart_utils
import yaml
from test_helpers import load_script_module

bundles_to_charts = load_script_module('bundles_to_charts', 'bundles-to-charts.py')
generate_charts = load_script_module('generate_charts', 'generate-charts.py')


IMAGE_MAPPINGS = {
    'my-operator': 'my_operator',
    'sidecar': 'sidecar_img',
}


def _build_chart(tmpdir, templates, values=None):
    chart = os.path.join(tmpdir, 'test-chart')
    tpl_dir = os.path.join(chart, 'templates')
    os.makedirs(tpl_dir)
    for filename, content in templates.items():
        with open(os.path.join(tpl_dir, filename), 'w') as f:
            if isinstance(content, str):
                f.write(content)
            else:
                yaml.dump(content, f, sort_keys=False)
    if values is None:
        values = {'global': {'imageOverrides': {}, 'pullPolicy': 'IfNotPresent'}}
    with open(os.path.join(chart, 'values.yaml'), 'w') as f:
        yaml.dump(values, f, sort_keys=False)
    with open(os.path.join(chart, 'Chart.yaml'), 'w') as f:
        yaml.dump({'apiVersion': 'v2', 'name': 'test-chart', 'version': '0.0.1'}, f, sort_keys=False)
    return chart


# ---------------------------------------------------------------------------
# 1. resource_kinds / namespace_scoped_kinds defined once
# ---------------------------------------------------------------------------

class TestUnifiedResourceKindsTables(unittest.TestCase):
    """Both scripts must use the same resource_kinds / namespace_scoped_kinds from chart_utils."""

    def test_chart_utils_is_the_source(self):
        """The canonical tables live in chart_utils, not duplicated in each script."""
        self.assertIsNotNone(chart_utils.RESOURCE_KINDS)
        self.assertIsNotNone(chart_utils.NAMESPACE_SCOPED_KINDS)

    def test_generate_charts_uses_chart_utils_kinds(self):
        """generate-charts.py imports from chart_utils, not a local copy."""
        # The import statement binds the name; check the object identity
        self.assertIs(generate_charts.RESOURCE_KINDS, chart_utils.RESOURCE_KINDS)
        self.assertIs(generate_charts.NAMESPACE_SCOPED_KINDS, chart_utils.NAMESPACE_SCOPED_KINDS)

    def test_bundles_to_charts_uses_chart_utils_kinds(self):
        """bundles-to-charts.py imports from chart_utils, not a local copy."""
        self.assertIs(bundles_to_charts.RESOURCE_KINDS, chart_utils.RESOURCE_KINDS)
        self.assertIs(bundles_to_charts.NAMESPACE_SCOPED_KINDS, chart_utils.NAMESPACE_SCOPED_KINDS)

    def test_resource_kinds_includes_full_superset(self):
        """The unified list includes all kinds from both old scripts."""
        expected_from_generate = {
            "AddOnTemplate", "Certificate", "ClusterManagementAddOn", "Issuer",
            "ManagedClusterSetBinding", "MulticlusterRoleAssignment",
            "Placement", "PodDisruptionBudget",
        }
        expected_from_bundles = {
            "ClusterRole", "ClusterRoleBinding", "ConfigMap", "Deployment",
            "MutatingWebhookConfiguration", "NetworkPolicy",
            "PersistentVolumeClaim", "Role", "RoleBinding", "Route",
            "Secret", "Service", "StatefulSet",
            "ValidatingWebhookConfiguration", "VerticalPodAutoscaler",
            "Job", "ConsolePlugin",
        }
        all_kinds = set(chart_utils.RESOURCE_KINDS)
        self.assertTrue(expected_from_generate.issubset(all_kinds))
        self.assertTrue(expected_from_bundles.issubset(all_kinds))


# ---------------------------------------------------------------------------
# 2. find_templates_of_type is the same function
# ---------------------------------------------------------------------------

class TestUnifiedFindTemplates(unittest.TestCase):
    """Both scripts use the exact same find_templates_of_type."""

    def test_same_function_object(self):
        self.assertIs(
            generate_charts.find_templates_of_type,
            bundles_to_charts.find_templates_of_type,
        )
        self.assertIs(
            generate_charts.find_templates_of_type,
            chart_utils.find_templates_of_type,
        )


# ---------------------------------------------------------------------------
# 3. injectHelmFlowControl converged
# ---------------------------------------------------------------------------

class TestUnifiedInjectHelmFlowControl(unittest.TestCase):
    """Both scripts use the same inject_helm_flow_control from chart_utils."""

    def test_same_function_object(self):
        self.assertIs(
            generate_charts.injectHelmFlowControl,
            chart_utils.inject_helm_flow_control,
        )
        self.assertIs(
            bundles_to_charts.injectHelmFlowControl,
            chart_utils.inject_helm_flow_control,
        )

    def test_writes_file_once(self):
        """inject_helm_flow_control should write the file only once (after the loop)."""
        source = inspect.getsource(chart_utils.inject_helm_flow_control)
        # Count file write operations (both with and without context manager)
        write_count = source.count("open(deployment, 'w'") + source.count('open(deployment, "w"')
        self.assertEqual(write_count, 1, "inject_helm_flow_control should write exactly once")

    def test_sizes_yaml_injection_supported(self):
        """The unified function accepts a sizes parameter."""
        sig = inspect.signature(chart_utils.inject_helm_flow_control)
        self.assertIn('sizes', sig.parameters)

    def test_env_detection_includes_dash_env(self):
        """The unified function detects '- env:' (from generate-charts)."""
        source = inspect.getsource(chart_utils.inject_helm_flow_control)
        self.assertIn('"- env:"', source)


# ---------------------------------------------------------------------------
# 4. Unified image-reference rewriting
# ---------------------------------------------------------------------------

class TestUnifiedImageRewriting(unittest.TestCase):
    """Image reference functions are shared between both scripts."""

    def test_fix_image_references_is_shared(self):
        self.assertIs(
            generate_charts.fixImageReferences,
            bundles_to_charts.fixImageReferences,
        )

    def test_fix_env_var_image_references_is_shared(self):
        self.assertIs(
            generate_charts.fixEnvVarImageReferences,
            bundles_to_charts.fixEnvVarImageReferences,
        )

    def test_fix_addon_template_image_references_is_shared(self):
        self.assertIs(
            generate_charts.fixImageReferencesForAddonTemplate,
            bundles_to_charts.fixImageReferencesForAddonTemplate,
        )

    def test_image_field_rewriting(self):
        """fix_image_references rewrites container image: fields."""
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'deploy.yaml': {
                    'apiVersion': 'apps/v1', 'kind': 'Deployment',
                    'metadata': {'name': 'test'},
                    'spec': {
                        'template': {
                            'spec': {
                                'containers': [{
                                    'name': 'mgr',
                                    'image': 'quay.io/example/my-operator:v1',
                                }],
                            },
                        },
                    },
                },
            })
            errors = chart_utils.fix_image_references(chart, IMAGE_MAPPINGS)
            self.assertEqual(errors, [])
            with open(os.path.join(chart, 'templates', 'deploy.yaml')) as f:
                dep = yaml.safe_load(f)
            img = dep['spec']['template']['spec']['containers'][0]['image']
            self.assertIn('imageOverrides.my_operator', img)

    def test_env_value_rewriting(self):
        """fix_env_var_image_references rewrites env[*].value fields."""
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'deploy.yaml': {
                    'apiVersion': 'apps/v1', 'kind': 'Deployment',
                    'metadata': {'name': 'test'},
                    'spec': {
                        'template': {
                            'spec': {
                                'containers': [{
                                    'name': 'mgr',
                                    'image': 'quay.io/example/my-operator:v1',
                                    'env': [
                                        {'name': 'SIDECAR_IMAGE', 'value': 'quay.io/example/sidecar:v1'},
                                    ],
                                }],
                            },
                        },
                    },
                },
            })
            errors = chart_utils.fix_env_var_image_references(chart, IMAGE_MAPPINGS)
            self.assertEqual(errors, [])
            with open(os.path.join(chart, 'templates', 'deploy.yaml')) as f:
                dep = yaml.safe_load(f)
            env_val = dep['spec']['template']['spec']['containers'][0]['env'][0]['value']
            self.assertIn('imageOverrides.sidecar_img', env_val)

    def test_addon_template_rewriting(self):
        """fix_addon_template_image_references handles AddOnTemplate manifests."""
        addon = {
            'apiVersion': 'addons.open-cluster-management.io/v1alpha1',
            'kind': 'AddOnTemplate',
            'metadata': {'name': 'test-addon'},
            'spec': {
                'agentSpec': {
                    'workload': {
                        'manifests': [{
                            'kind': 'Deployment',
                            'metadata': {'name': 'inner'},
                            'spec': {
                                'template': {
                                    'spec': {
                                        'containers': [{
                                            'name': 'mgr',
                                            'image': 'quay.io/example/my-operator:v1',
                                        }],
                                    },
                                },
                            },
                        }],
                    },
                },
            },
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {'addon.yaml': addon})
            errors = chart_utils.fix_addon_template_image_references(chart, IMAGE_MAPPINGS)
            self.assertEqual(errors, [])
            with open(os.path.join(chart, 'templates', 'addon.yaml')) as f:
                content = yaml.safe_load(f)
            inner_img = (
                content['spec']['agentSpec']['workload']['manifests'][0]
                ['spec']['template']['spec']['containers'][0]['image']
            )
            self.assertIn('imageOverrides.my_operator', inner_img)


# ---------------------------------------------------------------------------
# CodeRabbit review fixes
# ---------------------------------------------------------------------------

class TestParseImageRefRegistryPort(unittest.TestCase):
    """parse_image_ref must not treat a registry port colon as a tag separator."""

    def test_registry_with_port(self):
        """registry:5000/my-operator:v1.2 should parse tag=v1.2, not tag=5000/my-operator:v1.2."""
        ref = chart_utils.parse_image_ref("registry:5000/my-operator:v1.2")
        self.assertEqual(ref["tag"], "v1.2")
        self.assertEqual(ref["repository"], "my-operator")

    def test_registry_with_port_no_tag(self):
        """registry:5000/my-operator should have no tag, repository=my-operator."""
        ref = chart_utils.parse_image_ref("registry:5000/my-operator")
        self.assertIsNone(ref["tag"])
        self.assertEqual(ref["repository"], "my-operator")

    def test_simple_image_still_works(self):
        """quay.io/example/my-operator:latest should still parse correctly."""
        ref = chart_utils.parse_image_ref("quay.io/example/my-operator:latest")
        self.assertEqual(ref["tag"], "latest")
        self.assertEqual(ref["repository"], "my-operator")


class TestEnvListMarkerPreserved(unittest.TestCase):
    """inject_helm_flow_control must preserve the YAML '- ' list marker for env-first containers."""

    def test_dash_env_prefix_preserved(self):
        """A line '        - env:' must keep the '- ' prefix after injection."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            # Simulate a deployment YAML where env is the first field of a container
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "        - env:\n"
                    "          - name: FOO\n"
                    "            value: bar\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # The output must contain '- env:' with the list marker preserved
            self.assertIn("- env:", content)
            # And must NOT have a bare 'env:' without the list marker at that indent
            for output_line in content.splitlines():
                if "env:" in output_line and "proxyConfigs" not in output_line:
                    if output_line.strip().startswith("env:") or output_line.strip() == "env:":
                        # This is a plain env: without list marker — that's only OK
                        # if the original didn't have one. Since our input had "- env:",
                        # we should find "- env:" not bare "env:"
                        self.fail(
                            f"Expected '- env:' with list marker but got bare: {output_line!r}"
                        )
                    break


class TestRBACInjectionSplit(unittest.TestCase):
    """updateRBAC must stay separate from injectAnnotationsForAddonTemplate.

    Regression for the ACM-48518 convergence refactor, which merged the
    updateRBAC body into injectAnnotationsForAddonTemplate without adding
    its ``chartName`` argument (NameError: name 'chartName' is not defined).
    """

    def test_inject_annotations_does_not_require_chart_name(self):
        addon_template = {
            'apiVersion': 'addon.open-cluster-management.io/v1alpha1',
            'kind': 'AddOnTemplate',
            'metadata': {'name': 'test-addon'},
            'spec': {
                'agentSpec': {
                    'workload': {
                        'manifests': [{
                            'kind': 'Deployment',
                            'metadata': {'name': 'agent'},
                            'spec': {'template': {'metadata': {}, 'spec': {'containers': []}}},
                        }],
                    },
                },
            },
        }
        cluster_role = {
            'apiVersion': 'rbac.authorization.k8s.io/v1',
            'kind': 'ClusterRole',
            'metadata': {'name': 'agent'},
            'rules': [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'addon.yaml': addon_template,
                'role.yaml': cluster_role,
            })

            generate_charts.injectAnnotationsForAddonTemplate(chart)

            with open(os.path.join(chart, 'templates', 'addon.yaml')) as f:
                content = yaml.safe_load(f)
            annotations = content['spec']['agentSpec']['workload']['manifests'][0][
                'spec']['template']['metadata']['annotations']
            self.assertIn('target.workload.openshift.io/management', annotations)

    def test_update_rbac_prefixes_names_with_chart_name(self):
        cluster_role = {
            'apiVersion': 'rbac.authorization.k8s.io/v1',
            'kind': 'ClusterRole',
            'metadata': {'name': 'agent'},
            'rules': [],
        }
        role_binding = {
            'apiVersion': 'rbac.authorization.k8s.io/v1',
            'kind': 'RoleBinding',
            'metadata': {'name': 'agent', 'namespace': 'test'},
            'roleRef': {'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'Role', 'name': 'agent'},
            'subjects': [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'role.yaml': cluster_role,
                'binding.yaml': role_binding,
            })

            generate_charts.updateRBAC(chart, 'test-chart')

            prefix = '{{ .Values.org }}:{{ .Chart.Name }}:test-chart'
            with open(os.path.join(chart, 'templates', 'role.yaml')) as f:
                role = yaml.safe_load(f)
            self.assertEqual(role['metadata']['name'], prefix)

            with open(os.path.join(chart, 'templates', 'binding.yaml')) as f:
                binding = yaml.safe_load(f)
            self.assertEqual(binding['metadata']['name'], prefix)
            self.assertEqual(binding['roleRef']['name'], prefix)


# ---------------------------------------------------------------------------
# Static proxy env-var replacement
# ---------------------------------------------------------------------------

class TestStaticProxyEnvReplacement(unittest.TestCase):
    """inject_helm_flow_control must replace static HTTP_PROXY / HTTPS_PROXY /
    NO_PROXY env entries with the hubconfig proxyConfigs if/else pattern."""

    def test_all_three_proxy_vars_replaced(self):
        """Static HTTP_PROXY, HTTPS_PROXY, NO_PROXY are replaced with hubconfig pattern."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:\n"
                    "        - name: HTTP_PROXY\n"
                    "          value: http://proxy.example.com\n"
                    "        - name: HTTPS_PROXY\n"
                    "          value: https://proxy.example.com\n"
                    "        - name: NO_PROXY\n"
                    "          value: 127.0.0.1,localhost,.svc\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # Must contain the hubconfig if/else pattern
            self.assertIn("{{- if .Values.hubconfig.proxyConfigs }}", content)
            self.assertIn("{{- else }}", content)
            self.assertIn("{{ .Values.hubconfig.proxyConfigs.HTTP_PROXY }}", content)
            self.assertIn("{{ .Values.hubconfig.proxyConfigs.HTTPS_PROXY }}", content)
            self.assertIn("{{ .Values.hubconfig.proxyConfigs.NO_PROXY }}", content)
            # The else block must preserve the original NO_PROXY fallback
            self.assertIn("127.0.0.1,localhost,.svc", content)
            # Static proxy entries must be removed
            self.assertNotIn("http://proxy.example.com", content)
            self.assertNotIn("https://proxy.example.com", content)

    def test_no_proxy_fallback_preserved(self):
        """The original NO_PROXY value is used as the fallback in the else block."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:\n"
                    "        - name: NO_PROXY\n"
                    "          value: 10.0.0.0/8,172.16.0.0/12\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            self.assertIn("{{- else }}", content)
            self.assertIn("10.0.0.0/8,172.16.0.0/12", content)

    def test_non_proxy_env_vars_preserved(self):
        """Non-proxy env vars must remain untouched."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:\n"
                    "        - name: FOO\n"
                    "          value: bar\n"
                    "        - name: HTTP_PROXY\n"
                    "          value: http://proxy.example.com\n"
                    "        - name: NO_PROXY\n"
                    "          value: 127.0.0.1,localhost\n"
                    "        - name: BAZ\n"
                    "          value: qux\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # Proxy entries replaced
            self.assertIn("{{- if .Values.hubconfig.proxyConfigs }}", content)
            self.assertIn("{{- else }}", content)
            # Non-proxy vars preserved
            self.assertIn("- name: FOO", content)
            self.assertIn("value: bar", content)
            self.assertIn("- name: BAZ", content)
            self.assertIn("value: qux", content)

    def test_indentation_preserved(self):
        """The hubconfig pattern respects the upstream template's indentation level."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:\n"
                    "        - name: NO_PROXY\n"
                    "          value: 127.0.0.1,localhost\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # All '- name:' entries in the if/else block must share the same indent
            name_indents = []
            for output_line in content.splitlines():
                stripped = output_line.strip()
                if stripped.startswith("- name:") and "PROXY" in stripped:
                    leading = output_line[: len(output_line) - len(output_line.lstrip())]
                    name_indents.append(leading)
            self.assertTrue(len(name_indents) >= 2,
                            "Expected at least 2 proxy name entries")
            self.assertTrue(all(ind == name_indents[0] for ind in name_indents),
                            f"Indentation mismatch across proxy entries: {name_indents}")

    def test_indentation_preserved_no_bare_env(self):
        """When env: is not bare (skipped by first pass), the indent from the
        original static entries is preserved in the replacement."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            # env: line uses flow style so the bare-env check does NOT fire.
            # The list items sit at a known indent.
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:   # has entries\n"
                    "            - name: NO_PROXY\n"
                    "              value: 10.0.0.0/8\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # The replacement must use the 12-space indent of the original entries.
            # Check ALL matching NO_PROXY lines (both conditional and fallback).
            no_proxy_lines = [
                line for line in content.splitlines()
                if "- name: NO_PROXY" in line and "proxyConfigs" not in line
            ]
            self.assertTrue(no_proxy_lines,
                            "NO_PROXY fallback line not found in output")
            for match_line in no_proxy_lines:
                leading = match_line[: len(match_line) - len(match_line.lstrip())]
                self.assertEqual(leading, "            ",
                                 f"Expected 12-space indent, got {len(leading)} spaces")

    def test_bare_env_injection_still_works(self):
        """The existing bare-env injection path is not broken by the new code."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # Bare-env injection produces if-block WITHOUT else
            self.assertIn("{{- if .Values.hubconfig.proxyConfigs }}", content)
            self.assertIn("{{ .Values.hubconfig.proxyConfigs.HTTP_PROXY }}", content)
            self.assertNotIn("{{- else }}", content)

    def test_valuefrom_entries_left_untouched(self):
        """Proxy entries using valueFrom must not be replaced, and the if-block
        must not re-emit proxy names that already have valueFrom definitions."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:   # has entries\n"
                    "        - name: HTTP_PROXY\n"
                    "          valueFrom:\n"
                    "            configMapKeyRef:\n"
                    "              name: proxy-config\n"
                    "              key: http_proxy\n"
                    "        - name: NO_PROXY\n"
                    "          value: 127.0.0.1,localhost\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # valueFrom entry must remain completely untouched
            self.assertIn("valueFrom:", content)
            self.assertIn("configMapKeyRef:", content)
            self.assertIn("key: http_proxy", content)
            # The NO_PROXY with value: should still be replaced
            self.assertIn("{{- if .Values.hubconfig.proxyConfigs }}", content)
            self.assertIn("{{ .Values.hubconfig.proxyConfigs.NO_PROXY }}", content)
            # HTTP_PROXY must NOT appear in the if-block (it uses valueFrom)
            self.assertNotIn("proxyConfigs.HTTP_PROXY", content)

    def test_valuefrom_only_entries_not_collected(self):
        """When ALL proxy vars use valueFrom, no replacement should happen."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:   # has entries\n"
                    "        - name: HTTP_PROXY\n"
                    "          valueFrom:\n"
                    "            secretKeyRef:\n"
                    "              name: proxy-secret\n"
                    "              key: http\n"
                    "        - name: NO_PROXY\n"
                    "          valueFrom:\n"
                    "            configMapKeyRef:\n"
                    "              name: proxy-config\n"
                    "              key: no_proxy\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # No hubconfig replacement should be injected
            self.assertNotIn("hubconfig.proxyConfigs", content)
            # valueFrom entries must be untouched
            self.assertIn("valueFrom:", content)
            self.assertIn("secretKeyRef:", content)
            self.assertIn("configMapKeyRef:", content)

    def test_block_scalar_value_blanked_completely(self):
        """Block-scalar value lines (header + continuations) are fully removed
        from their original position and preserved in the else fallback."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:   # has entries\n"
                    "        - name: NO_PROXY\n"
                    "          value: |\n"
                    "            127.0.0.1\n"
                    "            localhost\n"
                    "            .svc\n"
                    "        - name: FOO\n"
                    "          value: bar\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # The hubconfig replacement must be present
            self.assertIn("{{- if .Values.hubconfig.proxyConfigs }}", content)
            self.assertIn("{{ .Values.hubconfig.proxyConfigs.NO_PROXY }}", content)
            # The else block must preserve the block scalar
            self.assertIn("{{- else }}", content)
            self.assertIn("value: |", content)
            # Block scalar content must appear exactly once (in the fallback)
            self.assertEqual(content.count("127.0.0.1"), 1,
                             "Block-scalar continuation should appear only in the else block")
            self.assertEqual(content.count("localhost"), 1)
            self.assertEqual(content.count(".svc"), 1)
            # Non-proxy vars untouched
            self.assertIn("- name: FOO", content)
            self.assertIn("value: bar", content)

    def test_multi_container_separate_groups(self):
        """Proxy entries in different containers get independent replacement blocks."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: container1\n"
                    "        env:\n"
                    "        - name: NO_PROXY\n"
                    "          value: 10.0.0.0/8\n"
                    "      - name: container2\n"
                    "        env:\n"
                    "        - name: NO_PROXY\n"
                    "          value: 172.16.0.0/12\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # Both containers should get the hubconfig pattern
            # Count occurrences: 2 if-blocks, 2 else-blocks
            self.assertEqual(content.count("{{- if .Values.hubconfig.proxyConfigs }}"), 2)
            self.assertEqual(content.count("{{- else }}"), 2)
            # Split by container boundary to isolate per-container checks
            output_lines = content.splitlines(keepends=True)
            container_starts = [
                i for i, ln in enumerate(output_lines)
                if ln.strip().startswith("- name: container")
            ]
            self.assertEqual(len(container_starts), 2,
                             "Expected exactly 2 container boundaries")
            c1_text = "".join(output_lines[container_starts[0]:container_starts[1]])
            c2_text = "".join(output_lines[container_starts[1]:])
            # Each container's section must contain only its own NO_PROXY fallback
            self.assertIn("10.0.0.0/8", c1_text,
                          "container1's section should contain its NO_PROXY fallback")
            self.assertNotIn("172.16.0.0/12", c1_text,
                             "container1's section should NOT contain container2's NO_PROXY")
            self.assertIn("172.16.0.0/12", c2_text,
                          "container2's section should contain its NO_PROXY fallback")
            self.assertNotIn("10.0.0.0/8", c2_text,
                             "container2's section should NOT contain container1's NO_PROXY")

    def test_multi_container_bare_env_scoping(self):
        """The backward lookup for the bare-env injection stays within the
        correct container and does not cross into a sibling's env block."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            # container1 has bare env (first pass handles it),
            # container2 has static proxy entries.
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: container1\n"
                    "        env:\n"
                    "      - name: container2\n"
                    "        env:\n"
                    "        - name: NO_PROXY\n"
                    "          value: 192.168.0.0/16\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # Split by container boundary for per-container assertions
            output_lines = content.splitlines(keepends=True)
            container_starts = [
                i for i, ln in enumerate(output_lines)
                if ln.strip().startswith("- name: container")
            ]
            self.assertEqual(len(container_starts), 2,
                             "Expected exactly 2 container boundaries")
            c1_text = "".join(output_lines[container_starts[0]:container_starts[1]])
            c2_text = "".join(output_lines[container_starts[1]:])
            # container1 (bare env) should NOT have an else block or fallback
            self.assertNotIn("{{- else }}", c1_text,
                             "container1 (bare env) should not have an else block")
            self.assertNotIn("192.168.0.0/16", c1_text,
                             "container1 should not have a NO_PROXY fallback value")
            # container2 should have the else block with its fallback
            self.assertIn("{{- else }}", c2_text,
                          "container2 should have an else block")
            self.assertIn("192.168.0.0/16", c2_text,
                          "container2 should have its NO_PROXY fallback")
            # Overall: exactly one else block
            self.assertEqual(content.count("{{- else }}"), 1)


    def test_block_scalar_content_not_matched(self):
        """Text like ``- name: NO_PROXY`` inside a block scalar value of a
        different env var must NOT be treated as a proxy entry."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:   # has entries\n"
                    "        - name: CONFIG\n"
                    "          value: |\n"
                    "            - name: NO_PROXY\n"
                    "              value: should-be-ignored\n"
                    "        - name: BAZ\n"
                    "          value: qux\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # The embedded text must NOT trigger proxy replacement
            self.assertNotIn("hubconfig.proxyConfigs", content)
            # The block scalar content must remain intact
            self.assertIn("- name: NO_PROXY", content)
            self.assertIn("should-be-ignored", content)
            self.assertIn("- name: BAZ", content)

    def test_valuefrom_proxy_not_emitted_in_if_block(self):
        """When HTTP_PROXY uses valueFrom and NO_PROXY uses value, the
        if-block must emit HTTPS_PROXY and NO_PROXY but NOT HTTP_PROXY."""
        with tempfile.TemporaryDirectory() as tmpdir:
            deploy_path = os.path.join(tmpdir, "deployment.yaml")
            with open(deploy_path, 'w') as f:
                f.write(
                    "spec:\n"
                    "  template:\n"
                    "    spec:\n"
                    "      containers:\n"
                    "      - name: manager\n"
                    "        env:\n"
                    "        - name: HTTP_PROXY\n"
                    "          valueFrom:\n"
                    "            configMapKeyRef:\n"
                    "              name: proxy-config\n"
                    "              key: http_proxy\n"
                    "        - name: NO_PROXY\n"
                    "          value: 127.0.0.1,localhost\n"
                )
            chart_utils.inject_helm_flow_control(deploy_path, "main")

            with open(deploy_path) as f:
                content = f.read()

            # HTTP_PROXY must NOT be in the if-block (it uses valueFrom)
            self.assertNotIn("proxyConfigs.HTTP_PROXY", content)
            # HTTPS_PROXY and NO_PROXY must be emitted
            self.assertIn("proxyConfigs.HTTPS_PROXY", content)
            self.assertIn("proxyConfigs.NO_PROXY", content)
            # valueFrom entry intact
            self.assertIn("valueFrom:", content)
            self.assertIn("configMapKeyRef:", content)


if __name__ == '__main__':
    unittest.main()
