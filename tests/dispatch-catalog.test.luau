local T = require("vise_test")
local calls = require("leonida_dispatch/missions/calls")

T.test("dispatch catalogue: ids are unique and every call has player-facing text", function()
    local ids = {}
    for _, kind in calls do
        T.truthy(type(kind.id) == "string" and kind.id ~= "")
        T.equal(ids[kind.id], nil)
        ids[kind.id] = true
        T.truthy(type(kind.title) == "string" and #kind.title > 0)
        T.truthy(type(kind.brief) == "string" and #kind.brief > 0)
    end
end)

T.test("dispatch catalogue: uninsured vehicle call guarantees missing insurance", function()
    local uninsured = nil
    for _, kind in calls do
        if kind.id == "uninsured" then uninsured = kind end
    end
    T.truthy(uninsured ~= nil)
    T.equal(uninsured.record.insurance, "None")
    T.equal(uninsured.more[1], "Controle de plaque positif : assurance absente.")
    T.equal(uninsured.more[2], "Un vehicule circule sans assurance valide. Procedez a une verification.")
end)

T.test("dispatch catalogue: new pedestrian calls use supported crime types", function()
    local expected = {
        assault_witness = { crime = "disturbance", on_foot = true },
        attempted_theft = { crime = "theft", on_foot = true },
    }
    local found = {}
    for _, kind in calls do
        local spec = expected[kind.id]
        if spec ~= nil then
            found[kind.id] = true
            T.equal(kind.crime, spec.crime)
            T.equal(kind.on_foot, spec.on_foot)
            T.truthy(type(kind.brief) == "string" and #kind.brief > 0)
            T.truthy(type(kind.more) == "table" and #kind.more >= 2)
        end
    end
    T.truthy(found.assault_witness)
    T.truthy(found.attempted_theft)
end)
