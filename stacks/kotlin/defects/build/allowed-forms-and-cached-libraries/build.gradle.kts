// every form the check allows
plugins {
    kotlin("jvm") version "2.4.21"
    kotlin("plugin.serialization") version "2.4.21"
    application
}

group = "app"
version = "1.0"

dependencies {
    implementation("org.xerial:sqlite-jdbc:3.54.1.0") // the driver
    implementation("org.postgresql:postgresql:42.7.15")
    runtimeOnly("com.kohlschutter.junixsocket:junixsocket-common:2.11.1")
    runtimeOnly("com.kohlschutter.junixsocket:junixsocket-native-common:2.11.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.11.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.13.0")
    implementation("org.jetbrains.kotlinx:kotlinx-datetime:0.8.0")
    implementation("com.zaxxer:HikariCP:7.1.0")
    implementation("org.apache.commons:commons-csv:1.14.1")
    implementation("org.slf4j:slf4j-api:2.0.20")
    runtimeOnly("ch.qos.logback:logback-classic:1.5.38")

    testImplementation(platform("org.junit:junit-bom:5.14.5"))
    testImplementation("org.junit.jupiter:junit-jupiter")
    testImplementation(kotlin("test"))
    testImplementation("io.kotest:kotest-property:6.2.7")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

kotlin { jvmToolchain(21) }

application {
    mainClass = "app.MainKt"
}

tasks.test { useJUnitPlatform() }
