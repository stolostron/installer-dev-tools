"""
Unit tests for the fixed-namespace chart-config option in generate-charts.py.

fixed_namespace hardcodes every namespace-scoped resource's metadata.namespace
(and RoleBinding/ClusterRoleBinding subject namespaces) to a literal string,
instead of the usual `{{ default "<chart literal>" .Values.global.namespace }}`
templating. This exists because some charts (e.g. dynamic-scoring-framework,
dynamic-scoring-sample-scorer) must install into a namespace the consuming
operator does not expose through its standard global.namespace value, and
`default(...)` is a no-op when the consumer always sets global.namespace
(as multiclusterhub-operator does).
"""

import os
import tempfile
import unittest

import yaml
from test_helpers import load_script_module

generate_charts = load_script_module('generate_charts', 'generate-charts.py')


def _build_chart(tmpdir, templates):
    """Create a minimal chart directory with the given template files."""
    chart = os.path.join(tmpdir, 'test-chart')
    tpl_dir = os.path.join(chart, 'templates')
    os.makedirs(tpl_dir)

    for filename, content in templates.items():
        with open(os.path.join(tpl_dir, filename), 'w') as f:
            yaml.dump(content, f, sort_keys=False)

    with open(os.path.join(chart, 'values.yaml'), 'w') as f:
        yaml.dump({'global': {'imageOverrides': {}, 'pullPolicy': 'IfNotPresent'}}, f)

    with open(os.path.join(chart, 'Chart.yaml'), 'w') as f:
        yaml.dump({'apiVersion': 'v2', 'name': 'test-chart', 'version': '0.0.1'}, f)

    return chart


class TestFixedNamespace(unittest.TestCase):
    """fixed_namespace must hardcode namespaces instead of templating them."""

    def setUp(self):
        os.environ.pop('ACM_RELEASE_VERSION', None)
        os.environ.pop('MCE_RELEASE_VERSION', None)

    def test_deployment_namespace_is_hardcoded(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'deploy.yaml': {
                    'apiVersion': 'apps/v1',
                    'kind': 'Deployment',
                    'metadata': {'name': 'controller'},
                    'spec': {},
                },
            })

            generate_charts.update_helm_resources(
                'test-chart', chart, False, [], [], 'release-5.1',
                fixed_namespace='dynamic-scoring',
            )

            with open(os.path.join(chart, 'templates', 'deploy.yaml')) as f:
                updated = yaml.safe_load(f)

            self.assertEqual(updated['metadata']['namespace'], 'dynamic-scoring')
            self.assertNotIn('{{', updated['metadata']['namespace'])

    def test_placeholder_namespace_resolves_to_literal_not_live_template(self):
        """A kind-generic PLACEHOLDER_NAMESPACE leak (e.g. from a CRD kind the
        generic metadata.namespace block does not cover) must still resolve
        to the fixed literal, not the live Helm expression."""
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'scorer.yaml': {
                    'apiVersion': 'dynamic-scoring.open-cluster-management.io/v1alpha1',
                    'kind': 'DynamicScorer',
                    'metadata': {'name': 'sample', 'namespace': 'PLACEHOLDER_NAMESPACE'},
                    'spec': {},
                },
            })

            generate_charts.update_helm_resources(
                'test-chart', chart, False, [], [], 'release-5.1',
                fixed_namespace='dynamic-scoring',
            )

            with open(os.path.join(chart, 'templates', 'scorer.yaml')) as f:
                updated = yaml.safe_load(f)

            self.assertEqual(updated['metadata']['namespace'], 'dynamic-scoring')

    def test_rolebinding_subject_namespace_is_hardcoded(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'rolebinding.yaml': {
                    'apiVersion': 'rbac.authorization.k8s.io/v1',
                    'kind': 'RoleBinding',
                    'metadata': {'name': 'controller-rb'},
                    'roleRef': {
                        'apiGroup': 'rbac.authorization.k8s.io',
                        'kind': 'Role',
                        'name': 'controller-role',
                    },
                    'subjects': [
                        {
                            'kind': 'ServiceAccount',
                            'name': 'controller-sa',
                            'namespace': 'open-cluster-management',
                        },
                    ],
                },
            })

            generate_charts.update_helm_resources(
                'test-chart', chart, False, [], [], 'release-5.1',
                fixed_namespace='dynamic-scoring',
            )

            with open(os.path.join(chart, 'templates', 'rolebinding.yaml')) as f:
                updated = yaml.safe_load(f)

            self.assertEqual(updated['metadata']['namespace'], 'dynamic-scoring')
            self.assertEqual(updated['subjects'][0]['namespace'], 'dynamic-scoring')

    def test_cluster_scoped_kinds_are_not_given_a_namespace(self):
        """fixed_namespace must never add metadata.namespace to cluster-scoped
        kinds like ClusterRole -- that field doesn't exist on those kinds."""
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'clusterrole.yaml': {
                    'apiVersion': 'rbac.authorization.k8s.io/v1',
                    'kind': 'ClusterRole',
                    'metadata': {'name': 'dynamic-scoring-addon'},
                    'rules': [],
                },
            })

            generate_charts.update_helm_resources(
                'test-chart', chart, False, [], [], 'release-5.1',
                fixed_namespace='dynamic-scoring',
            )

            with open(os.path.join(chart, 'templates', 'clusterrole.yaml')) as f:
                updated = yaml.safe_load(f)

            self.assertNotIn('namespace', updated['metadata'])

    def test_without_fixed_namespace_behavior_is_unchanged(self):
        """Charts that don't opt in keep the existing default(...) templating."""
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'deploy.yaml': {
                    'apiVersion': 'apps/v1',
                    'kind': 'Deployment',
                    'metadata': {'name': 'controller', 'namespace': 'open-cluster-management'},
                    'spec': {},
                },
            })

            generate_charts.update_helm_resources(
                'test-chart', chart, False, [], [], 'release-5.1',
            )

            with open(os.path.join(chart, 'templates', 'deploy.yaml')) as f:
                updated = yaml.safe_load(f)

            self.assertEqual(
                updated['metadata']['namespace'],
                '{{ default "open-cluster-management" .Values.global.namespace }}',
            )


class TestUpdateResourcesServiceAccount(unittest.TestCase):
    """updateResources' ServiceAccount handling must keep the fixed namespace
    instead of popping it -- ServiceAccounts normally carry no namespace at
    all, relying on the consuming operator's implicit stamping fallback,
    which is exactly what fixed-namespace charts must not depend on."""

    def _build_chart(self, tmpdir, chart_name, content):
        chart_dir = os.path.join(tmpdir, 'charts', 'toggle', chart_name)
        tpl_dir = os.path.join(chart_dir, 'templates')
        os.makedirs(tpl_dir)
        with open(os.path.join(tpl_dir, 'sa.yaml'), 'w') as f:
            yaml.dump(content, f, sort_keys=False)
        return tmpdir

    def test_namespace_is_kept_when_fixed_namespace_set(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            outputDir = self._build_chart(tmpdir, 'test-chart', {
                'apiVersion': 'v1',
                'kind': 'ServiceAccount',
                'metadata': {'name': 'controller-sa'},
            })
            chart = {
                'name': 'test-chart',
                'always-or-toggle': 'toggle',
                'fixed-namespace': 'dynamic-scoring',
            }

            generate_charts.updateResources(outputDir, 'test-repo', chart, 'release-5.1')

            with open(os.path.join(outputDir, 'charts', 'toggle', 'test-chart', 'templates', 'sa.yaml')) as f:
                updated = yaml.safe_load(f)
            self.assertEqual(updated['metadata']['namespace'], 'dynamic-scoring')

    def test_namespace_is_stripped_without_fixed_namespace(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            outputDir = self._build_chart(tmpdir, 'test-chart', {
                'apiVersion': 'v1',
                'kind': 'ServiceAccount',
                'metadata': {'name': 'controller-sa', 'namespace': 'whatever'},
            })
            chart = {'name': 'test-chart', 'always-or-toggle': 'toggle'}

            generate_charts.updateResources(outputDir, 'test-repo', chart, 'release-5.1')

            with open(os.path.join(outputDir, 'charts', 'toggle', 'test-chart', 'templates', 'sa.yaml')) as f:
                updated = yaml.safe_load(f)
            self.assertNotIn('namespace', updated['metadata'])


class TestClusterManagementAddOnFixedNamespace(unittest.TestCase):
    """ClusterManagementAddOn's own metadata.namespace is correctly never
    set (it's cluster-scoped), but its installStrategy.placements[].namespace
    references a *different* resource's namespace -- a chart-owned Placement,
    for example. That nested reference must also honor fixed_namespace, or
    installStrategy ends up pointing at a Placement that doesn't exist in
    the namespace the Placement itself actually landed in."""

    def test_installstrategy_placement_namespace_is_hardcoded(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'cma.yaml': {
                    'apiVersion': 'addon.open-cluster-management.io/v1beta1',
                    'kind': 'ClusterManagementAddOn',
                    'metadata': {'name': 'dynamic-scoring-framework'},
                    'spec': {
                        'installStrategy': {
                            'type': 'Placements',
                            'placements': [{
                                'name': 'dynamic-scoring-placement',
                                'namespace': 'open-cluster-management',
                            }],
                        },
                    },
                },
            })

            generate_charts.update_helm_resources(
                'test-chart', chart, False, [], [], 'release-5.1',
                fixed_namespace='dynamic-scoring',
            )

            with open(os.path.join(chart, 'templates', 'cma.yaml')) as f:
                updated = yaml.safe_load(f)

            # The CMA resource itself is cluster-scoped -- no metadata.namespace.
            self.assertNotIn('namespace', updated['metadata'])
            placement = updated['spec']['installStrategy']['placements'][0]
            self.assertEqual(placement['namespace'], 'dynamic-scoring')
            self.assertNotIn('{{', placement['namespace'])


class TestEnsureFixedNamespaceResource(unittest.TestCase):
    """ensure_fixed_namespace_resource must synthesize a Namespace manifest
    only when one doesn't already exist for the fixed namespace."""

    def test_synthesizes_namespace_when_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'deploy.yaml': {
                    'apiVersion': 'apps/v1',
                    'kind': 'Deployment',
                    'metadata': {'name': 'controller'},
                    'spec': {},
                },
            })

            generate_charts.ensure_fixed_namespace_resource(chart, 'dynamic-scoring')

            ns_path = os.path.join(chart, 'templates', '00-dynamic-scoring-namespace.yaml')
            self.assertTrue(os.path.exists(ns_path))
            with open(ns_path) as f:
                ns = yaml.safe_load(f)
            self.assertEqual(ns['kind'], 'Namespace')
            self.assertEqual(ns['metadata']['name'], 'dynamic-scoring')

    def test_does_not_duplicate_existing_namespace(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'ns.yaml': {
                    'apiVersion': 'v1',
                    'kind': 'Namespace',
                    'metadata': {'name': 'dynamic-scoring'},
                },
            })

            generate_charts.ensure_fixed_namespace_resource(chart, 'dynamic-scoring')

            synthesized_path = os.path.join(chart, 'templates', '00-dynamic-scoring-namespace.yaml')
            self.assertFalse(os.path.exists(synthesized_path))

    def test_renames_mismatched_existing_namespace_instead_of_duplicating(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            chart = _build_chart(tmpdir, {
                'ns.yaml': {
                    'apiVersion': 'v1',
                    'kind': 'Namespace',
                    'metadata': {'name': 'dynamic-scoring-sample-scorer'},
                },
            })

            generate_charts.ensure_fixed_namespace_resource(chart, 'dynamic-scoring')

            with open(os.path.join(chart, 'templates', 'ns.yaml')) as f:
                renamed = yaml.safe_load(f)
            self.assertEqual(renamed['metadata']['name'], 'dynamic-scoring')

            synthesized_path = os.path.join(chart, 'templates', '00-dynamic-scoring-namespace.yaml')
            self.assertFalse(os.path.exists(synthesized_path))


if __name__ == '__main__':
    unittest.main()
