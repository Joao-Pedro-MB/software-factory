plugins {
    kotlin("jvm") version "2.4.21"
    application
}

dependencies {
    implementation(libs.sqlite)
    implementation(libs.postgresql)
    runtimeOnly(libs.junixsocket.common)
    runtimeOnly(libs.junixsocket.native)

    testImplementation(platform(libs.junit.bom))
    testImplementation(libs.junit.jupiter)
    testImplementation(kotlin("test"))
    testImplementation(libs.kotest.property)
    testRuntimeOnly(libs.junit.launcher)
}

application {
    mainClass.set("app.MainKt")
}

tasks.test {
    useJUnitPlatform()
}
