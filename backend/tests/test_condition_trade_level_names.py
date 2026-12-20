"""A General condition named for a level ("1st Floor") is General on the server too, as on the canvas
(lib/conditionTrades.js saysFloorFinish; tester W14). A floor finish's words still file it under Flooring."""
import project_scope


def test_a_level_name_is_not_a_floor_finish():
    for name in ('1st Floor', 'Ground floor', 'Floor 2', 'Main floor', '3RD FLOOR'):
        assert project_scope._trade_group({'name': name, 'trade': 'general'}, []) == 'general', name
    for name in ('Floor tile', '1st floor carpet', 'Ground floor LVT', 'Rubber base'):
        assert project_scope._trade_group({'name': name, 'trade': 'general'}, []) == 'flooring', name
