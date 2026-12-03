"""
Unit tests for the useGlobalSetPlacement support in generate-charts.py.

useGlobalSetPlacement repoints a chart's ClusterManagementAddOn at the
externally managed `global` Placement in the `open-cluster-management-global-set`
namespace (provisioned by the hub's cluster-manager/backplane-operator)
instead of a Placement/ManagedClusterSetBinding the chart renders itself.
"""

import os
import tempfile
import unittest

import yaml
from test_helpers import load_script_module

generate_charts = load_script_module('generate_charts', 'generate-charts.py')


def cluster_management_addon(name, placements=None):
    """Builds a minimal ClusterManagementAddOn, optionally with an installStrategy."""
    addon = {
        'apiVersion': 'addon.open-cluster-management.io/v1beta1',
        'kind': 'ClusterManagementAddOn',
        'metadata': {'name': name},
        'spec': {},
    }
    if placements is not None:
        addon['spec']['installStrategy'] = {
            'placements': [{'name': placement_name} for placement_name in placements],
            'type': 'Placements',
        }
    return addon


def managed_cluster_set_binding(name, cluster_set, namespace='open-cluster-management'):
    return {
        'apiVersion': 'cluster.open-cluster-management.io/v1beta2',
        'kind': 'ManagedClusterSetBinding',
        'metadata': {'name': name, 'namespace': namespace},
        'spec': {'clusterSet': cluster_set},
    }


def placement(name, cluster_sets=None, namespace='open-cluster-management'):
    resource = {
        'apiVersion': 'cluster.open-cluster-management.io/v1beta1',
        'kind': 'Placement',
        'metadata': {'name': name, 'namespace': namespace},
        'spec': {},
    }
    if cluster_sets is not None:
        resource['spec']['clusterSets'] = cluster_sets
    return resource


class TestUseExternalGlobalPlacement(unittest.TestCase):
    """Test cases for useExternalGlobalPlacement."""

    def test_overwrites_existing_install_strategy(self):
        addon = cluster_management_addon('dynamic-scoring-framework', placements=['dynamic-scoring-placement'])

        previous = generate_charts.useExternalGlobalPlacement(addon)

        self.assertEqual(previous, ['dynamic-scoring-placement'])
        self.assertEqual(addon['spec']['installStrategy'], {
            'placements': [{
                'name': 'global',
                'namespace': 'open-cluster-management-global-set',
                'rolloutStrategy': {'type': 'All'},
            }],
            'type': 'Placements',
        })

    def test_sets_install_strategy_when_absent(self):
        addon = cluster_management_addon('dynamic-scoring-framework')

        previous = generate_charts.useExternalGlobalPlacement(addon)

        self.assertEqual(previous, [])
        self.assertEqual(
            addon['spec']['installStrategy']['placements'][0]['namespace'],
            'open-cluster-management-global-set',
        )

    def test_returns_empty_list_without_spec(self):
        self.assertEqual(generate_charts.useExternalGlobalPlacement({}), [])

    def test_collects_all_previous_placement_names(self):
        addon = cluster_management_addon('multi', placements=['placement-a', 'placement-b'])

        previous = generate_charts.useExternalGlobalPlacement(addon)

        self.assertEqual(previous, ['placement-a', 'placement-b'])


class TestRemoveChartOwnedGlobalPlacementResources(unittest.TestCase):
    """Test cases for remove_chart_owned_global_placement_resources."""

    def _write(self, tmp, filename, resource):
        path = os.path.join(tmp, filename)
        with open(path, 'w') as f:
            yaml.dump(resource, f)
        return path

    def test_removes_global_managedclustersetbinding(self):
        with tempfile.TemporaryDirectory() as tmp:
            binding_path = self._write(
                tmp, 'global-managedclustersetbinding.yaml',
                managed_cluster_set_binding('global', 'global'),
            )

            generate_charts.remove_chart_owned_global_placement_resources(tmp, [])

            self.assertFalse(os.path.exists(binding_path))

    def test_removes_superseded_placement(self):
        with tempfile.TemporaryDirectory() as tmp:
            placement_path = self._write(
                tmp, 'dynamic-scoring-placement-placement.yaml',
                placement('dynamic-scoring-placement', cluster_sets=['global']),
            )

            generate_charts.remove_chart_owned_global_placement_resources(
                tmp, ['dynamic-scoring-placement'],
            )

            self.assertFalse(os.path.exists(placement_path))

    def test_leaves_unrelated_placement_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            other_path = self._write(
                tmp, 'openshift-cnv-placement.yaml',
                placement('openshift-cnv'),
            )

            generate_charts.remove_chart_owned_global_placement_resources(
                tmp, ['dynamic-scoring-placement'],
            )

            self.assertTrue(os.path.exists(other_path))

    def test_leaves_non_global_managedclustersetbinding_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            binding_path = self._write(
                tmp, 'default-managedclustersetbinding.yaml',
                managed_cluster_set_binding('default', 'default'),
            )

            generate_charts.remove_chart_owned_global_placement_resources(tmp, [])

            self.assertTrue(os.path.exists(binding_path))

    def test_noop_with_no_superseded_names_and_missing_dir(self):
        # Must not raise when there is nothing to do and the directory
        # doesn't exist (e.g. called defensively from a code path that
        # didn't actually render anything).
        generate_charts.remove_chart_owned_global_placement_resources(
            '/nonexistent/path', [],
        )


class TestUpdateResourcesGlobalSetPlacementWiring(unittest.TestCase):
    """End-to-end test of the useGlobalSetPlacement chart-config flag through updateResources."""

    def _write_template(self, templates_dir, filename, resource):
        with open(os.path.join(templates_dir, filename), 'w') as f:
            yaml.dump(resource, f)

    def test_full_flow_repoints_addon_and_removes_chart_owned_resources(self):
        with tempfile.TemporaryDirectory() as outputDir:
            chart = {
                'name': 'dynamic-scoring-framework',
                'always-or-toggle': 'toggle',
                'escape-template-variables': [],
                'useGlobalSetPlacement': True,
            }
            templates_dir = os.path.join(
                outputDir, 'charts', chart['always-or-toggle'], chart['name'], 'templates',
            )
            os.makedirs(templates_dir)

            self._write_template(
                templates_dir, 'dynamic-scoring-framework-clustermanagementaddon.yaml',
                cluster_management_addon('dynamic-scoring-framework', placements=['dynamic-scoring-placement']),
            )
            self._write_template(
                templates_dir, 'global-managedclustersetbinding.yaml',
                managed_cluster_set_binding('global', 'global'),
            )
            self._write_template(
                templates_dir, 'dynamic-scoring-placement-placement.yaml',
                placement('dynamic-scoring-placement', cluster_sets=['global']),
            )

            errors = generate_charts.updateResources(outputDir, {}, chart, None)

            self.assertEqual(errors, [])
            remaining = sorted(os.listdir(templates_dir))
            self.assertEqual(remaining, ['dynamic-scoring-framework-clustermanagementaddon.yaml'])

            with open(os.path.join(templates_dir, remaining[0])) as f:
                addon = yaml.safe_load(f)

            self.assertEqual(addon['spec']['installStrategy'], {
                'placements': [{
                    'name': 'global',
                    'namespace': 'open-cluster-management-global-set',
                    'rolloutStrategy': {'type': 'All'},
                }],
                'type': 'Placements',
            })

    def test_auto_install_for_all_clusters_still_works_when_flag_unset(self):
        """useGlobalSetPlacement must not change behavior for existing charts."""
        with tempfile.TemporaryDirectory() as outputDir:
            chart = {
                'name': 'mtv-integrations',
                'always-or-toggle': 'toggle',
                'escape-template-variables': [],
                'auto-install-for-all-clusters': True,
            }
            templates_dir = os.path.join(
                outputDir, 'charts', chart['always-or-toggle'], chart['name'], 'templates',
            )
            os.makedirs(templates_dir)

            # No installStrategy upstream: auto-install-for-all-clusters should set one.
            self._write_template(
                templates_dir, 'proxy-cclm-clustermanagementaddon.yaml',
                cluster_management_addon('proxy-cclm'),
            )
            self._write_template(
                templates_dir, 'global-managedclustersetbinding.yaml',
                managed_cluster_set_binding('global', 'global'),
            )

            errors = generate_charts.updateResources(outputDir, {}, chart, None)

            self.assertEqual(errors, [])
            # Orphaned binding is left alone, matching today's real behavior
            # for mtv-integrations (useGlobalSetPlacement is opt-in only).
            remaining = sorted(os.listdir(templates_dir))
            self.assertEqual(remaining, [
                'global-managedclustersetbinding.yaml',
                'proxy-cclm-clustermanagementaddon.yaml',
            ])

            with open(os.path.join(templates_dir, 'proxy-cclm-clustermanagementaddon.yaml')) as f:
                addon = yaml.safe_load(f)

            self.assertEqual(
                addon['spec']['installStrategy']['placements'][0]['namespace'],
                'open-cluster-management-global-set',
            )


if __name__ == '__main__':
    unittest.main()
