# Constellation Insights

Constellation Insights is the application scientists use to combine measurements,
compare models and replay events. Its first Huron organization shares the same name.

## Language

### Where data comes from

**Organization**

The Huron owner of a set of catalogs and the boundary for an analytical storage bucket.
The development organization uses the slug `constellation-insights`.

**Provider catalog**

The part of an organization's collection devoted to products from one publisher.
The NOAA catalog groups missions under namespaces such as Constellation GOES-R.

**Provider**

The organization that publishes a particular data product. NASA publishes FIRMS detections
from NOAA-20, so the provider can differ from the spacecraft operator.

**Constellation**

A named family of spacecraft, such as GOES-R.

**Platform**

The satellite or observing network to which a measurement belongs. GOES-19 is one platform in
GOES-R, including when its operational role changes.

**Source product**

The observations, forecasts or other data a provider releases under a particular identity.
Its processing level describes the work already performed by the provider.

### Arrays and products

**File collection**

A set of original files described together in Huron. A version of those files can be the
source of one or more array datasets.

**ArrayFrame**

One named, typed array of values together with its ordered dimensions, coordinates and
scientific attributes. Flash energy indexed by observation is an ArrayFrame.

**Dataset**

A collection of related ArrayFrames that share coordinates and provenance. The energy,
duration and area of the same flashes belong to one dataset.

**Calibration**

A procedure that relates instrument readings to reference values. A calibrated product
records its procedure, coefficients and uncertainty.

**Harmonized dataset**

Measurements given consistent units, coordinates, identities and quality flags. Harmonization
can apply to one platform or combine several.

**Derived product**

A calculated result such as a flash rate, a map of fire intensity or a set of storm tracks.

### Studies and events

**Phenomenology**

A subject of study, such as lightning, that brings together data, methods and ways to examine them.

**Phenomenologies catalog**

The `phenomenologies` catalog holds the organization's merged observations, summaries and
model results. Each subject has a namespace such as `lightning`, with a repository for
each independently published model family.

**Study**

An analysis of a defined set of observations using a particular method or comparison of methods.

**Measurement model**

A method that selects or transforms observations and preserves their source identities.
A quality screen selects the flashes eligible for a study.

**Event model**

A method that identifies events and assigns observations to them. A storm detector might
link nearby clusters of flashes over time.

**Model run**

One application of a specified model version and parameters to a fixed set of input revisions
over a defined interval.

**Event**

A group of observations identified by a particular detector or selected by a person. Two models
can assign the same flash to different candidate thunderstorms.

**Membership**

The association between one observation and one event, including the evidence for that assignment.

**Replay**

A time-ordered view of an event's members and relevant surrounding observations.
